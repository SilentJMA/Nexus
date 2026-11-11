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
    "answer_hit": 0,
    "answer_miss": 0,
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
    # Feed the same numbers into Prometheus so dashboards / alerts don't have
    # to scrape log lines.
    try:
        from app.observability import llm_tokens
        if input_tokens:
            llm_tokens.labels(provider=provider, model=model, kind="input").inc(input_tokens)
        if output_tokens:
            llm_tokens.labels(provider=provider, model=model, kind="output").inc(output_tokens)
        if cache_read:
            llm_tokens.labels(provider=provider, model=model, kind="cache_read").inc(cache_read)
        if cache_write:
            llm_tokens.labels(provider=provider, model=model, kind="cache_write").inc(cache_write)
    except Exception:
        logger.debug("llm_tokens metric update failed", exc_info=True)
    # Per-request accumulator so the query handler can post the exact
    # totals to track_token_usage + persist a token_usage row.
    try:
        from app import usage
        usage.record_call(
            provider, model,
            input_tokens=input_tokens, output_tokens=output_tokens,
            cache_read=cache_read, cache_write=cache_write,
        )
    except Exception:
        logger.debug("usage accumulator record failed", exc_info=True)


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
        client = Redis.from_url(_redis_url, decode_responses=True, max_connections=50)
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


def _bump_cache_metric(cache: str, hit: bool) -> None:
    try:
        from app.observability import cache_hits, cache_misses
        (cache_hits if hit else cache_misses).labels(cache=cache).inc()
    except Exception:
        logger.debug("cache metric bump failed", exc_info=True)


async def get_embedding(key: str) -> list[float] | None:
    """Return a cached embedding, checking the in-process LRU then Redis."""
    hit = _lru.get(key)
    if hit is not None:
        _lru.move_to_end(key)
        _stats["embed_hit"] += 1
        _bump_cache_metric("embed", True)
        return hit
    r = await _get_redis()
    if r is not None:
        try:
            raw = await r.get(key)
            if raw:
                vec = json.loads(raw)
                _lru_put(key, vec)
                _stats["embed_hit"] += 1
                _bump_cache_metric("embed", True)
                return vec
        except Exception:
            logger.debug("embedding cache read failed", exc_info=True)
    _stats["embed_miss"] += 1
    _bump_cache_metric("embed", False)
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
        _bump_cache_metric("rerank", True)
        return hit
    r = await _get_redis()
    if r is not None:
        try:
            raw = await r.get(key)
            if raw is not None:
                score = float(raw)
                _score_lru_put(key, score)
                _stats["rerank_hit"] += 1
                _bump_cache_metric("rerank", True)
                return score
        except Exception:
            logger.debug("rerank cache read failed", exc_info=True)
    _stats["rerank_miss"] += 1
    _bump_cache_metric("rerank", False)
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


# ---------------------------------------------------------------------------
# Semantic answer cache (ticket 007) — opt-in, per-project scope
# ---------------------------------------------------------------------------
#
# Entries live under a *scope key* derived from the embedding model, the sorted
# project ids in scope, and each project's **generation** counter. Finishing a
# sync of any source linked to a project bumps that project's generation, which
# silently orphans every answer cached under the old scope key — no scanning or
# explicit deletes, and the orphans expire with their TTL. A stale answer can
# therefore never outlive the sources it was drawn from.

ANSWER_TTL_SECONDS = 3_600
_ANSWER_LRU_MAX_SCOPES = 64
_ANSWER_MIRROR_MAX_AGE = 30.0  # seconds before a locally mirrored scope is re-read from Redis

_answer_lru: "OrderedDict[str, tuple[float, dict[str, dict]]]" = OrderedDict()
_generations: dict[str, int] = {}  # process-local fallback when Redis is down


async def project_generation(project_id: str) -> int:
    r = await _get_redis()
    if r is not None:
        try:
            v = await r.get(f"acgen:{project_id}")
            return int(v or 0)
        except Exception:
            pass
    return _generations.get(project_id, 0)


async def bump_project_generation(project_ids: list[str]) -> None:
    """Invalidate every cached answer whose scope includes any of these projects.

    The "all projects" scope has its own generation (``*``), bumped on every
    call — including with an empty list, for a source that belongs to no
    project but is still searched when nothing is selected.
    """
    r = await _get_redis()
    for pid in [*project_ids, ALL_PROJECTS]:
        pid = str(pid)
        _generations[pid] = _generations.get(pid, 0) + 1
        if r is not None:
            try:
                await r.incr(f"acgen:{pid}")
            except Exception:
                logger.debug("Redis generation bump failed for %s", pid, exc_info=True)
    # Local mirrors are keyed by the old scope key; drop them so they can't serve stale hits.
    _answer_lru.clear()


ALL_PROJECTS = "*"


def normalize_question(text: str) -> str:
    """Case, whitespace and trailing punctuation do not make a different question."""
    return " ".join(text.split()).lower().rstrip(" ?!.")


def _entry_id(scope_key: str, query: str) -> str:
    return hashlib.sha256(f"{scope_key}\x00{normalize_question(query)}".encode()).hexdigest()[:16]


def _fresh(entry: dict, ttl: int) -> bool:
    import time as _time
    return _time.time() - float(entry.get("created", 0.0)) < ttl


async def find_exact_answer(scope_key: str, query: str, ttl: int = ANSWER_TTL_SECONDS) -> dict | None:
    """The stored answer to this very question, if any — no embedding call needed."""
    entry = (await _load_answers(scope_key)).get(_entry_id(scope_key, query))
    if entry is None or not _fresh(entry, ttl):
        return None
    _stats["answer_hit"] += 1
    return {**entry, "similarity": 1.0}


async def answer_scope_key(embed_model_id: str, project_ids: list[str]) -> str:
    pids = sorted(str(p) for p in project_ids) or [ALL_PROJECTS]
    gens = [await project_generation(p) for p in pids]
    raw = embed_model_id + "\x00" + "\x00".join(f"{p}@{g}" for p, g in zip(pids, gens))
    return "ac:" + hashlib.sha256(raw.encode()).hexdigest()


def _cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


async def _load_answers(scope_key: str) -> dict[str, dict]:
    import time as _time

    now = _time.monotonic()
    mirrored = _answer_lru.get(scope_key)
    if mirrored is not None and now - mirrored[0] < _ANSWER_MIRROR_MAX_AGE:
        _answer_lru.move_to_end(scope_key)
        return mirrored[1]
    entries: dict[str, dict] = mirrored[1] if mirrored is not None else {}
    r = await _get_redis()
    if r is not None:
        try:
            raw = await r.hgetall(scope_key)
            entries = {k: json.loads(v) for k, v in raw.items()}
        except Exception:
            logger.debug("Redis answer-cache read failed", exc_info=True)
    _answer_lru[scope_key] = (now, entries)
    _answer_lru.move_to_end(scope_key)
    while len(_answer_lru) > _ANSWER_LRU_MAX_SCOPES:
        _answer_lru.popitem(last=False)
    return entries


async def find_answer(
    scope_key: str, vec: list[float], threshold: float, ttl: int = ANSWER_TTL_SECONDS,
) -> dict | None:
    """Return the best cached answer whose query embedding is within ``threshold``."""
    entries = await _load_answers(scope_key)
    best: dict | None = None
    best_sim = threshold
    for entry in entries.values():
        if not _fresh(entry, ttl):
            continue
        sim = _cosine(vec, entry.get("embedding", []))
        if sim >= best_sim:
            best, best_sim = entry, sim
    if best is None:
        _stats["answer_miss"] += 1
        return None
    _stats["answer_hit"] += 1
    return {**best, "similarity": best_sim}


async def store_answer(
    scope_key: str,
    vec: list[float],
    *,
    query: str,
    answer: str,
    citations: list[dict],
    related: list[str] | None = None,
    ttl: int = ANSWER_TTL_SECONDS,
    max_entries: int = 32,
) -> None:
    import time as _time

    entry_id = _entry_id(scope_key, query)
    entry: dict = {
        "query": query,
        "embedding": [round(x, 4) for x in vec],
        "answer": answer,
        "citations": citations,
        "created": _time.time(),
    }
    if related:
        entry["related"] = related
    entries = await _load_answers(scope_key)
    entries[entry_id] = entry
    # Evict oldest beyond the per-scope cap.
    evicted: list[str] = []
    while len(entries) > max_entries:
        oldest = min(entries, key=lambda k: entries[k].get("created", 0.0))
        entries.pop(oldest)
        evicted.append(oldest)
    r = await _get_redis()
    if r is not None:
        try:
            await r.hset(scope_key, entry_id, json.dumps(entry))
            if evicted:
                await r.hdel(scope_key, *evicted)
            await r.expire(scope_key, ttl)
        except Exception:
            logger.debug("Redis answer-cache write failed", exc_info=True)
