"""Process-wide cache for deterministic sub-computations (currently query embeddings).

Two layers, both degrade safely:

  1. A bounded in-process LRU (always on) — shared across the per-request
     ``SearchPipeline`` instances within one worker, and size-capped so it can
     never grow without bound (the old per-pipeline ``dict`` did).
  2. Redis (when reachable) — shared across workers and surviving restarts.

If Redis is unavailable the cache still works, just process-local — the same
optional-Redis degradation used in ``app/api/ratelimit.py``.

Wayfinder: implements the substrate decision (ticket 002) and the query-embedding
cache (ticket 003) of the "query-path caching" map.
"""

from __future__ import annotations

import hashlib
import json
import logging
from collections import OrderedDict

from redis.asyncio import Redis

logger = logging.getLogger(__name__)

# Query embeddings are deterministic per (model, text), so they can live a long
# time; a day keeps the cache warm across a working session without pinning
# stale model output forever.
EMBED_TTL_SECONDS = 86_400
_EMBED_LRU_MAX = 4_096

# Rerank scores are deterministic per (model, query, document) but a document's
# relevance can shift as its neighbours change, so keep them fresher than embeddings.
RERANK_TTL_SECONDS = 21_600  # 6h
_SCORE_LRU_MAX = 8_192

_redis_url = "redis://localhost:6379/0"
_redis: Redis | None = None
_redis_tried = False
_lru: "OrderedDict[str, list[float]]" = OrderedDict()
_score_lru: "OrderedDict[str, float]" = OrderedDict()

# Process-wide counters — the baseline measurement hook (ticket 001).
# ``tokens_*`` are accumulated by the providers from the usage blocks the paid
# APIs return; ``tokens_cache_read`` is the prompt-caching win (ticket 005).
_stats = {
    "embed_hit": 0,
    "embed_miss": 0,
    "rerank_hit": 0,
    "rerank_miss": 0,
    "tokens_input": 0,
    "tokens_output": 0,
    "tokens_cache_read": 0,
    "tokens_cache_write": 0,
}


def stats() -> dict[str, int]:
    """Snapshot of cache hit/miss and token counters."""
    return dict(_stats)


def record_usage(
    provider: str,
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cache_read: int = 0,
    cache_write: int = 0,
) -> None:
    """Accumulate a completion's token usage and log it (one line per LLM call)."""
    _stats["tokens_input"] += input_tokens
    _stats["tokens_output"] += output_tokens
    _stats["tokens_cache_read"] += cache_read
    _stats["tokens_cache_write"] += cache_write
    logger.info(
        "llm usage: provider=%s model=%s input=%d cache_read=%d cache_write=%d output=%d",
        provider, model, input_tokens, cache_read, cache_write, output_tokens,
    )


def reset_stats() -> None:
    for k in _stats:
        _stats[k] = 0


def configure(redis_url: str | None) -> None:
    """Point the cache at a Redis URL (call once at startup). None keeps the default."""
    global _redis_url, _redis, _redis_tried
    if redis_url:
        _redis_url = redis_url
    # Force re-connect on next use in case the URL changed.
    _redis = None
    _redis_tried = False


async def _get_redis() -> Redis | None:
    global _redis, _redis_tried
    if _redis is not None:
        return _redis
    if _redis_tried:
        return None
    _redis_tried = True
    try:
        client = Redis.from_url(_redis_url, decode_responses=True)
        await client.ping()
        _redis = client
        return _redis
    except Exception:
        logger.info("Redis unavailable; embedding cache is process-local only")
        return None


def embedding_key(model_id: str, text: str) -> str:
    """Stable cache key for a query embedding.

    Normalizes whitespace and case so trivially different spellings of the same
    query share a vector, and namespaces by the embedding model so a provider or
    model change never returns a vector from a different space.
    """
    norm = " ".join(text.split()).lower()
    digest = hashlib.sha256(f"{model_id}\x00{norm}".encode()).hexdigest()
    return f"emb:{digest}"


def _lru_put(key: str, vec: list[float]) -> None:
    _lru[key] = vec
    _lru.move_to_end(key)
    while len(_lru) > _EMBED_LRU_MAX:
        _lru.popitem(last=False)


async def get_embedding(key: str) -> list[float] | None:
    """Return a cached embedding, checking the in-process LRU then Redis."""
    hit = _lru.get(key)
    if hit is not None:
        _lru.move_to_end(key)
        _stats["embed_hit"] += 1
        return hit
    r = await _get_redis()
    if r is not None:
        try:
            raw = await r.get(key)
            if raw:
                vec = json.loads(raw)
                _lru_put(key, vec)
                _stats["embed_hit"] += 1
                return vec
        except Exception:
            logger.debug("embedding cache read failed", exc_info=True)
    _stats["embed_miss"] += 1
    return None


async def set_embedding(key: str, vec: list[float], ttl: int = EMBED_TTL_SECONDS) -> None:
    """Store an embedding in both the LRU and Redis (best-effort)."""
    _lru_put(key, vec)
    r = await _get_redis()
    if r is not None:
        try:
            await r.set(key, json.dumps(vec), ex=ttl)
        except Exception:
            logger.debug("embedding cache write failed", exc_info=True)


def rerank_key(model_id: str, query: str, content: str) -> str:
    """Stable cache key for one document's rerank score against a query."""
    norm_q = " ".join(query.split()).lower()
    ch = hashlib.sha256(content.encode()).hexdigest()
    digest = hashlib.sha256(f"{model_id}\x00{norm_q}\x00{ch}".encode()).hexdigest()
    return f"rr:{digest}"


def _score_lru_put(key: str, score: float) -> None:
    _score_lru[key] = score
    _score_lru.move_to_end(key)
    while len(_score_lru) > _SCORE_LRU_MAX:
        _score_lru.popitem(last=False)


async def get_rerank_score(key: str) -> float | None:
    """Return a cached rerank score (LRU then Redis), counting hits/misses."""
    hit = _score_lru.get(key)
    if hit is not None:
        _score_lru.move_to_end(key)
        _stats["rerank_hit"] += 1
        return hit
    r = await _get_redis()
    if r is not None:
        try:
            raw = await r.get(key)
            if raw is not None:
                score = float(raw)
                _score_lru_put(key, score)
                _stats["rerank_hit"] += 1
                return score
        except Exception:
            logger.debug("rerank cache read failed", exc_info=True)
    _stats["rerank_miss"] += 1
    return None


async def set_rerank_score(key: str, score: float, ttl: int = RERANK_TTL_SECONDS) -> None:
    """Store a rerank score in both the LRU and Redis (best-effort)."""
    _score_lru_put(key, score)
    r = await _get_redis()
    if r is not None:
        try:
            await r.set(key, score, ex=ttl)
        except Exception:
            logger.debug("rerank cache write failed", exc_info=True)


async def close() -> None:
    """Release the Redis connection (call at shutdown)."""
    global _redis, _redis_tried
    if _redis is not None:
        try:
            await _redis.aclose()
        except Exception:
            pass
    _redis = None
    _redis_tried = False


def _lru_clear() -> None:
    """Test helper — drop the in-process layers."""
    _lru.clear()
    _score_lru.clear()
