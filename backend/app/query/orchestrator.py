"""Query orchestrator — the deep module behind the /query endpoint.

Interface: query(text, project_ids, ...) → AsyncIterator[SSEEvent]

All search, synthesis, answer-caching, RELATED extraction, and error
classification live here. The HTTP handler is a thin adapter that turns
the iterator into a StreamingResponse.
"""

from __future__ import annotations

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator

from app import cache as answer_cache
from app.synthesis_prompt import SYNTHESIS_PROMPT

logger = logging.getLogger(__name__)

HISTORY_TURNS = 6

RELATED_SUFFIX = (
    "\n\nAfter your answer, on a new line, write exactly `---RELATED---` followed by "
    "3 related follow-up questions the user might ask, one per line, numbered. "
    "These must be self-contained questions (not referencing 'the above' or 'this'). "
    "If you cannot think of good follow-ups, omit the block entirely."
)


@dataclass(slots=True)
class SSEEvent:
    """A single server-sent event ready for serialisation."""
    event: str
    data: dict[str, Any]

    def encode(self) -> str:
        return f"event: {self.event}\ndata: {json.dumps(self.data)}\n\n"


class QueryOrchestrator:
    """Orchestrates search → synthesis → streaming for a single query.

    Constructed once at app startup with the provider registry and settings.
    The search pipeline is passed per-call because it is scoped to a DB session.
    """

    def __init__(
        self,
        provider_registry: Any,
        settings: Any,
    ) -> None:
        self._registry = provider_registry
        self._settings = settings

    async def query(
        self,
        text: str,
        project_ids: list[str],
        pipeline: Any,
        *,
        history: list[dict[str, str]] | None = None,
        tools: list[str] | None = None,
        max_results: int = 10,
        filters: Any | None = None,
        is_disconnected: Any | None = None,
        restricted: bool = False,
        personal_context: str | None = None,
    ) -> AsyncIterator[SSEEvent]:
        """Run the full query pipeline, yielding SSE events as they occur."""
        t_request = time.perf_counter()
        hist = history or []

        ac_cfg = self._settings.search.answer_cache
        ac_scope: str | None = None
        ac_vec: list[float] | None = None

        # A first question (no history to depend on) can be answered from the
        # cache. An empty allow-list means every project is eligible.
        # Under project scoping ``project_ids`` is the caller's effective scope,
        # so the cache key below differs between users who can read different
        # projects; a scope of nothing is never cached.
        # An answer shaped by one person's memory is theirs alone: it is never
        # served from, or written to, the cache that other people share.
        cacheable = ac_cfg.enabled and not hist and not personal_context and not (restricted and not project_ids) and (
            not ac_cfg.project_ids
            or (bool(project_ids) and all(p in ac_cfg.project_ids for p in project_ids))
        )
        if cacheable:
            try:
                ac_scope = await answer_cache.answer_scope_key(
                    self._registry.embed_model_id(), project_ids
                )
                # The very same question again: answer without touching a model.
                hit = await answer_cache.find_exact_answer(ac_scope, text, ac_cfg.ttl_seconds)
                if hit is None:
                    # A rephrasing: one embedding call, then compare.
                    ac_vec = await pipeline.embed_query(text)
                    hit = await answer_cache.find_answer(
                        ac_scope, ac_vec, ac_cfg.similarity_threshold, ac_cfg.ttl_seconds
                    )
            except Exception:
                logger.debug("answer cache lookup failed", exc_info=True)
                hit = None

            if hit is not None:
                cached_evidence = hit.get("citations") or []
                yield SSEEvent("status", {"stage": "cached", "similarity": round(hit["similarity"], 4)})
                yield SSEEvent("evidence", {"items": cached_evidence})
                yield SSEEvent("token", {"text": hit["answer"]})
                cached_related = hit.get("related") or []
                if cached_related:
                    yield SSEEvent("related", {"questions": cached_related})
                yield SSEEvent("done", {"cached": True})
                elapsed = time.perf_counter() - t_request
                logger.info(
                    "synthesis timings: answer-cache hit similarity=%.4f total=%.2fs",
                    hit["similarity"], elapsed,
                )
                try:
                    from app.observability import cache_hits, query_duration
                    cache_hits.labels(cache="answer").inc()
                    query_duration.labels(stage="full", cached="true").observe(elapsed)
                except Exception:
                    logger.debug("answer-cache hit metric failed", exc_info=True)
                return

        yield SSEEvent("status", {"stage": "planning"})

        answer_parts: list[str] = []
        t_synth = time.perf_counter()
        t_first: float | None = None
        evidence_chars = 0
        evidence: list[dict[str, Any]] = []

        try:
            yield SSEEvent("status", {
                "stage": "searching",
                "detail": {"retriever_count": len(tools) if tools else 0},
            })

            search_filters = None
            if filters:
                from datetime import datetime as _dt
                from app.search.pipeline import SearchFilters
                search_filters = SearchFilters(
                    source_types=filters.source_types,
                    source_ids=filters.source_ids,
                    date_after=_dt.fromisoformat(filters.date_after) if filters.date_after else None,
                    date_before=_dt.fromisoformat(filters.date_before) if filters.date_before else None,
                    metadata_filters=filters.metadata,
                )

            search_result = await pipeline.search(
                query=text,
                project_ids=project_ids,
                tools=tools,
                filters=search_filters,
                restricted=restricted,
            )

            yield SSEEvent("status", {"stage": "reading", "detail": {"result_count": search_result.fused_count}})
            if search_result.rerank_ran:
                yield SSEEvent("status", {"stage": "reranking"})

            evidence = [
                {
                    "content": r.content,
                    "source_url": r.source_url,
                    "source_type": r.source_type,
                    "source_name": r.source_name,
                    "score": r.score,
                    **location_of(r.metadata),
                }
                for r in search_result.evidence[:max_results]
            ]
            # Indirect prompt injection: instructions planted in indexed
            # documents. Findings go to the route (which persists them); in
            # "drop" mode the poisoned chunks never reach the synthesizer.
            from app import guardrails
            evidence, evidence_findings = guardrails.scan_evidence(
                evidence, getattr(self._settings, "guardrails", None),
            )
            if evidence_findings:
                yield SSEEvent("guardrail", {"findings": [f.as_dict() for f in evidence_findings]})

            yield SSEEvent("evidence", {"items": evidence})

            yield SSEEvent("status", {"stage": "synthesizing"})

            synthesizer = self._registry.get_synthesize_provider()
            search_cfg = self._settings.search

            messages: list[dict[str, str]] = [{"role": "system", "content": SYNTHESIS_PROMPT}]
            if personal_context:
                messages.append({"role": "system", "content": personal_context})
            messages.extend(_budget_history(hist, search_cfg.synthesis_max_history_chars))

            if evidence:
                numbered = _shape_evidence(
                    evidence,
                    per_item=search_cfg.synthesis_max_chars_per_item,
                    total=search_cfg.synthesis_max_total_chars,
                )
                evidence_chars = len(numbered)
                user_content = f"Evidence:\n{numbered}\n\nQuestion: {text}"
            else:
                user_content = (
                    f"Question: {text}\n\n(No matching documents were found in the selected projects.)"
                )
            user_content += RELATED_SUFFIX
            messages.append({"role": "user", "content": user_content})

            async for chunk in synthesizer.complete(
                messages, temperature=float(getattr(search_cfg, "synthesis_temperature", 0.1)),
            ):
                if is_disconnected and await is_disconnected():
                    logger.info("Client disconnected during synthesis")
                    break
                if t_first is None:
                    t_first = time.perf_counter()
                answer_parts.append(chunk)
                yield SSEEvent("token", {"text": chunk})

            full_answer = "".join(answer_parts)
            clean_answer, related = _extract_related(full_answer)
            if clean_answer != full_answer:
                answer_parts = [clean_answer]
            if related:
                yield SSEEvent("related", {"questions": related})

            yield SSEEvent("done", {})

            # Never cache "the sources don't cover this": the next sync may fix
            # it, and a cached non-answer would hide that for the whole TTL.
            from app.evals.scoring import score_answer
            answered = bool(evidence) and not score_answer(clean_answer, evidence).abstained
            if ac_scope is not None and ac_vec is not None and answered and answer_parts:
                try:
                    await answer_cache.store_answer(
                        ac_scope, ac_vec,
                        query=text,
                        answer=clean_answer,
                        citations=evidence,
                        related=related,
                        ttl=ac_cfg.ttl_seconds,
                        max_entries=ac_cfg.max_entries_per_scope,
                    )
                except Exception:
                    logger.debug("answer cache store failed", exc_info=True)
        except Exception as exc:
            classified = classify_query_error(exc)
            try:
                from app.observability import query_errors
                query_errors.labels(kind=classified.get("kind", "unknown")).inc()
            except Exception:
                logger.debug("query_errors metric bump failed", exc_info=True)
            yield SSEEvent("error", classified)
        finally:
            t_done = time.perf_counter()
            logger.info(
                "synthesis timings: ttft=%.2fs stream=%.2fs total=%.2fs evidence_items=%d evidence_chars=%d answer_chars=%d",
                (t_first - t_synth) if t_first else -1.0,
                t_done - t_synth,
                t_done - t_request,
                len(evidence), evidence_chars, sum(len(p) for p in answer_parts),
            )
            try:
                from app.observability import query_duration
                if t_first is not None:
                    query_duration.labels(stage="synth", cached="false").observe(t_done - t_synth)
                query_duration.labels(stage="full", cached="false").observe(t_done - t_request)
            except Exception:
                logger.debug("query_duration metric observe failed", exc_info=True)



# ---------------------------------------------------------------------------
# Helpers (moved from routes.py)
# ---------------------------------------------------------------------------

def _extract_related(text: str) -> tuple[str, list[str]]:
    """Split answer text from the ---RELATED--- follow-up block."""
    match = re.search(r'\n*-{0,3}RELATED-{2,3}\s*\n', text, re.IGNORECASE)
    if not match:
        return text, []
    answer = text[:match.start()].rstrip()
    block = text[match.end():]
    questions = [
        re.sub(r"^\d+[\.\)]\s*", "", line.strip())
        for line in block.strip().splitlines()
        if line.strip() and re.match(r"^\d+[\.\)]", line.strip())
    ]
    return answer, questions[:3]


def _clip(text_: str, limit: int) -> str:
    if limit <= 0:
        return ""
    if len(text_) <= limit:
        return text_
    cut = text_.rfind(" ", int(limit * 0.6), limit)
    if cut == -1:
        cut = limit
    return text_[:cut].rstrip() + " …"


def _budget_history(history: list[dict[str, str]], total: int) -> list[dict[str, str]]:
    """Keep the newest turns that fit in ``total`` characters, oldest dropped first.

    A turn is a user message plus the replies that follow it. Older turns are kept
    whole or not at all; the newest is clipped when it alone exceeds the budget, so
    a follow-up to one long answer still sees it. A leading reply with no question
    is dropped: providers such as Anthropic reject a conversation that opens with
    the assistant.
    """
    if total <= 0:
        return []
    turns: list[list[dict[str, str]]] = []
    for m in history:
        if m["role"] == "user" or not turns:
            turns.append([])
        turns[-1].append(m)
    turns = [t for t in turns if t[0]["role"] == "user"]

    kept: list[list[dict[str, str]]] = []
    used = 0
    for turn in reversed(turns):
        size = sum(len(m["content"]) for m in turn)
        if used + size <= total:
            kept.append(turn)
            used += size
            continue
        if not kept:
            kept.append(_clip_turn(turn, total))
        break
    return [m for turn in reversed(kept) for m in turn]


def _clip_turn(turn: list[dict[str, str]], total: int) -> list[dict[str, str]]:
    """Fit one turn into ``total`` characters: question to at most a quarter, replies share the rest."""
    question = _clip(turn[0]["content"], max(total // 4, total - sum(len(m["content"]) for m in turn[1:])))
    remaining = total - len(question)
    clipped = [{"role": turn[0]["role"], "content": question}]
    for m in turn[1:]:
        content = _clip(m["content"], remaining)
        if not content:
            break
        clipped.append({"role": m["role"], "content": content})
        remaining -= len(content)
    return clipped


_LOCATION_KEYS = ("page_start", "page_end", "slide_start", "slide_end")


def location_of(metadata: dict[str, Any] | None) -> dict[str, int]:
    """Where in its document a chunk sits (page or slide range), when known."""
    found: dict[str, int] = {}
    for key in _LOCATION_KEYS:
        value = (metadata or {}).get(key)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            found[key] = value
    return found


def describe_location(item: dict[str, Any]) -> str:
    """"page 3", "pages 3-4", "slide 7" - for the evidence header the model reads."""
    for kind in ("page", "slide"):
        start, end = item.get(f"{kind}_start"), item.get(f"{kind}_end")
        if start:
            return f"{kind}s {start}-{end}" if end and end != start else f"{kind} {start}"
    return ""


def _shape_evidence(evidence: list[dict[str, Any]], *, per_item: int, total: int) -> str:
    """Render the numbered evidence block sent to the synthesizer within a size budget."""
    parts: list[str] = []
    used = 0
    for i, e in enumerate(evidence):
        where = describe_location(e)
        header = f"[{i + 1}] {e['source_name']}{', ' + where if where else ''} — {e['source_url']}"
        remaining = total - used - len(header) - 1
        if remaining <= 0:
            parts.append(f"{header}\n(omitted for length)")
            continue
        content = _clip(e["content"], min(per_item, remaining))
        used += len(header) + 1 + len(content)
        parts.append(f"{header}\n{content}")
    return "\n\n".join(parts)


def classify_query_error(exc: Exception) -> dict[str, Any]:
    """Classify an exception into a user-facing error code and message."""
    msg = str(exc).lower()
    detail = str(exc)
    if isinstance(exc, (ConnectionError, OSError)) or any(
        k in msg for k in ("connection refused", "connection attempt", "connect call failed", "no route to host", "name or service not known")
    ):
        return {"code": "provider_connection", "message": detail}
    if "timeout" in msg or "timed out" in msg:
        return {"code": "provider_timeout", "message": detail}
    if any(k in msg for k in ("401", "unauthorized", "invalid api key", "authentication")):
        return {"code": "provider_auth", "message": detail}
    if any(k in msg for k in ("rate limit", "429", "too many requests")):
        return {"code": "provider_rate_limit", "message": detail}
    if any(k in msg for k in ("model not found", "does not exist", "model_not_found", "no models loaded", "model is not loaded")):
        return {"code": "provider_model", "message": detail}
    if any(k in msg for k in ("400 bad request", "422 unprocessable", "invalid request")):
        return {"code": "provider_connection", "message": detail}
    if "no provider configured" in msg or "no synthesize provider" in msg or "no embed" in msg:
        return {"code": "no_provider", "message": detail}
    return {"code": "unknown", "message": detail}
