"""EvalService — persists evaluations and owns the background judge queue.

Interface (what the query route needs to know):

- ``record(db, ...)``        — score an answer and add its row to the caller's
  session (flush, no commit — the route commits with the assistant message).
- ``schedule_judge(id, …)``  — after that commit, hand the answer to the LLM
  judge. Returns immediately; the judge writes its verdict with its own session.
- ``record_blocked(...)``    — log a request the input guardrail refused.
- ``set_feedback(db, ...)``  — thumbs up / down from the user who asked.

The judge is best-effort by construction: bounded concurrency, a cap on the
backlog, and every failure ends in ``judge_status='failed'`` rather than an
exception anyone has to handle.
"""

from __future__ import annotations

import asyncio
import logging
import random
from datetime import datetime, timezone
from typing import Any, Iterable
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app import guardrails, usage
from app.evals.judge import judge_answer
from app.evals.scoring import HeuristicScores, overall_score, score_answer
from app.models.schema import GuardrailEvent, QueryEvaluation

logger = logging.getLogger(__name__)

# Judge tasks waiting or running beyond this are dropped (status 'skipped').
_MAX_BACKLOG = 200


class EvalService:
    def __init__(self, session_factory: Any, provider_registry: Any, settings: Any) -> None:
        self._session_factory = session_factory
        self._registry = provider_registry
        self._settings = settings
        self._sem = asyncio.Semaphore(max(1, int(settings.evals.judge_max_concurrency)))
        self._tasks: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------ write

    async def record(
        self,
        db: AsyncSession,
        *,
        user_id: UUID | None,
        conversation_id: UUID | None,
        message_id: UUID | None,
        project_ids: list[str],
        query: str,
        answer: str,
        evidence: list[dict[str, Any]],
        cached: bool = False,
        latency_ms: int | None = None,
        findings: Iterable[guardrails.Finding] = (),
    ) -> QueryEvaluation | None:
        cfg = self._settings.evals
        findings = list(findings)
        if not cfg.enabled:
            # Guardrail findings are still worth keeping without an evaluation.
            self._add_events(db, findings, user_id=user_id, evaluation_id=None, query=query)
            await db.flush()
            return None

        scores = score_answer(answer, evidence)
        flags = list(scores.flags)
        for f in findings:
            if f.rule not in flags:
                flags.append(f.rule)

        overall = overall_score(scores)
        if overall is not None and overall < cfg.low_score_threshold and "low_score" not in flags:
            flags.append("low_score")

        row = QueryEvaluation(
            id=uuid4(),
            user_id=user_id,
            conversation_id=conversation_id,
            message_id=message_id,
            project_ids=list(project_ids or []),
            query=query if cfg.store_text else None,
            answer=answer if cfg.store_text else None,
            citation_coverage=scores.citation_coverage,
            citation_validity=scores.citation_validity,
            overall=overall,
            evidence_count=scores.evidence_count,
            evidence_used=scores.evidence_used,
            top_evidence_score=scores.top_evidence_score,
            abstained=scores.abstained,
            cached=cached,
            flags=flags,
            judge_status="pending" if self._should_judge(scores, cached) else "skipped",
            latency_ms=latency_ms,
        )
        db.add(row)
        await db.flush()
        self._add_events(db, findings, user_id=user_id, evaluation_id=row.id, query=query)
        await db.flush()

        _observe("citation_coverage", scores.citation_coverage)
        _observe("citation_validity", scores.citation_validity)
        return row

    def schedule_judge(
        self,
        evaluation_id: UUID,
        *,
        query: str,
        answer: str,
        evidence: list[dict[str, Any]],
    ) -> bool:
        """Queue the LLM judge for a committed row whose status is ``pending``.

        Takes the id rather than the ORM row: the caller has committed by now,
        and touching an expired row from an async session would trigger a
        lazy load. Returns False if the judge will not run.
        """
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False
        over_capacity = len(self._tasks) >= _MAX_BACKLOG
        coro = (
            self._mark(evaluation_id, "skipped")
            if over_capacity
            else self._run_judge(evaluation_id, query=query, answer=answer, evidence=evidence)
        )
        task = loop.create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return not over_capacity

    async def record_blocked(
        self, *, user_id: UUID | None, query: str, findings: Iterable[guardrails.Finding],
    ) -> None:
        """Persist the findings for a request refused before retrieval."""
        try:
            async with self._session_factory() as db:
                found = list(findings)
                self._add_events(db, found, user_id=user_id, evaluation_id=None, query=query)
                # The audit trail notes that a request was refused and by which
                # rule; the text stays in guardrail_events only.
                from app.repositories.audit import AuditRepository
                # Only a refusal is audited; a redaction that let the question
                # through is not a block.
                rule = next((f.rule for f in found if f.action == "block"), None)
                if rule is not None:
                    await AuditRepository(db).record(user_id, "guardrail_block", "guardrails", {"rule": rule})
                await db.commit()
        except Exception:
            logger.warning("Failed to persist guardrail events", exc_info=True)

    async def set_feedback(
        self, db: AsyncSession, evaluation_id: UUID, user_id: UUID, *, rating: int, comment: str | None,
    ) -> QueryEvaluation | None:
        row = await db.get(QueryEvaluation, evaluation_id)
        if row is None or row.user_id != user_id:
            return None
        row.feedback = rating if rating in (1, -1) else None
        row.feedback_comment = (comment or "").strip()[:2000] or None
        row.feedback_at = datetime.now(timezone.utc)
        flags = [f for f in (row.flags or []) if f != "negative_feedback"]
        if row.feedback == -1:
            flags.append("negative_feedback")
        row.flags = flags
        await db.flush()
        return row

    async def drain(self, timeout: float = 5.0) -> None:
        """Wait for in-flight judge tasks (shutdown + tests)."""
        if self._tasks:
            await asyncio.wait(list(self._tasks), timeout=timeout)

    # --------------------------------------------------------------- internals

    def _should_judge(self, scores: HeuristicScores, cached: bool) -> bool:
        cfg = self._settings.evals
        if not cfg.llm_judge or cached:
            return False
        if scores.evidence_count == 0:
            return False  # nothing to ground against
        return random.random() < float(cfg.judge_sample_rate)

    def _add_events(
        self,
        db: AsyncSession,
        findings: list[guardrails.Finding],
        *,
        user_id: UUID | None,
        evaluation_id: UUID | None,
        query: str,
    ) -> None:
        if not findings:
            return
        preview = guardrails.redact_for_storage(query)
        for f in findings:
            db.add(GuardrailEvent(
                user_id=user_id,
                evaluation_id=evaluation_id,
                stage=f.stage,
                rule=f.rule,
                action=f.action,
                detail=f.detail[:512],
                query_preview=preview,
            ))
            try:
                # A copy for the export sink: what fired, never the text.
                from app import audit_sink
                audit_sink.emit({
                    "ts": datetime.now(timezone.utc).isoformat(), "seq": None, "action": "guardrail",
                    "actor": audit_sink.actor(user_id), "resource": f"guardrails/{f.rule}",
                    "details": {"stage": f.stage, "rule": f.rule, "outcome": f.action},
                    "entry_hash": None,
                })
            except Exception:
                logger.debug("guardrail sink emit failed", exc_info=True)
            try:
                from app.observability import guardrail_events
                guardrail_events.labels(stage=f.stage, rule=f.rule, action=f.action).inc()
            except Exception:
                logger.debug("guardrail metric bump failed", exc_info=True)

    async def _mark(self, evaluation_id: UUID, status: str) -> None:
        try:
            async with self._session_factory() as db:
                row = await db.get(QueryEvaluation, evaluation_id)
                if row is not None:
                    row.judge_status = status
                    await db.commit()
        except Exception:
            logger.debug("judge status update failed", exc_info=True)

    async def _run_judge(
        self, evaluation_id: UUID, *, query: str, answer: str, evidence: list[dict[str, Any]],
    ) -> None:
        cfg = self._settings.evals
        # Fresh accumulator: judge tokens are billed to the instance, not the
        # user who asked the question.
        acc = usage.begin()
        async with self._sem:
            try:
                provider = self._registry.get_distill_provider()
                result = await judge_answer(
                    provider,
                    question=query,
                    answer=answer,
                    evidence=evidence,
                    max_evidence_chars=int(cfg.judge_max_evidence_chars),
                )
            except Exception as exc:
                logger.info("LLM judge failed for %s: %s", evaluation_id, exc)
                await self._mark(evaluation_id, "failed")
                return

        try:
            async with self._session_factory() as db:
                row = await db.get(QueryEvaluation, evaluation_id)
                if row is None:
                    return
                row.groundedness = result.groundedness
                row.relevance = result.relevance
                row.judge_rationale = result.rationale
                row.unsupported_claims = result.unsupported_claims
                row.judge_status = "done"
                try:
                    row.judge_model = self._registry.distill_model_id()
                except Exception:
                    row.judge_model = ""

                heuristics = HeuristicScores(
                    citation_coverage=row.citation_coverage,
                    citation_validity=row.citation_validity,
                    evidence_count=row.evidence_count,
                    evidence_used=row.evidence_used,
                    top_evidence_score=row.top_evidence_score,
                    abstained=row.abstained,
                )
                row.overall = overall_score(
                    heuristics, groundedness=result.groundedness, relevance=result.relevance,
                )
                flags = [f for f in (row.flags or []) if f != "low_score"]
                if result.groundedness < 0.5:
                    flags.append("low_groundedness")
                if result.relevance < 0.5 and not row.abstained:
                    flags.append("low_relevance")
                if row.overall is not None and row.overall < cfg.low_score_threshold:
                    flags.append("low_score")
                row.flags = flags
                await db.commit()
        except Exception:
            logger.warning("Failed to store judge verdict for %s", evaluation_id, exc_info=True)
            return

        _observe("groundedness", result.groundedness)
        _observe("relevance", result.relevance)
        await usage.persist(self._session_factory, user_id=None, entries=list(acc.entries))


def _observe(metric: str, value: float | None) -> None:
    if value is None:
        return
    try:
        from app.observability import eval_score
        eval_score.labels(metric=metric).observe(value)
    except Exception:
        logger.debug("eval_score metric observe failed", exc_info=True)
