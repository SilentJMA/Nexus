"""Quality routes — admin evaluation console + user feedback."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.auth import get_current_user, require_role
from app.models.schema import User
from app.repositories.quality import QualityRepository

quality_router = APIRouter(prefix="/api")


def _present(rows: list[dict[str, Any]], settings: Any, *, hide_text: tuple[str, ...] = ()) -> list[dict[str, Any]]:
    """Shape repository rows for an administrator: who is shown as what.

    ``user`` is the address, or a pseudonym when the installation hides
    identities; ``user_email`` is then empty. With identities hidden and text
    storage off, the fields in ``hide_text`` are blanked too, so nobody can
    read what an individual asked.
    """
    from app.privacy import pseudonymizer

    p = pseudonymizer(settings)
    blank = p.enabled and not settings.evals.store_text
    shaped = []
    for row in rows:
        row = dict(row)
        user_id = row.pop("user_id", None)
        row["user"] = p.label(user_id, row.get("user_email"))
        row["pseudonymized"] = p.enabled and user_id is not None
        if p.enabled:
            row["user_email"] = None
        if blank:
            for key in hide_text:
                if key in row:
                    row[key] = None
        shaped.append(row)
    return shaped


def _window(days: int) -> int:
    return max(1, min(int(days), 365))


class FeedbackRequest(BaseModel):
    rating: int = Field(description="1 = helpful, -1 = not helpful, 0 = clear")
    comment: str | None = Field(default=None, max_length=2000)


@quality_router.post("/evaluations/{evaluation_id}/feedback")
async def submit_feedback(
    evaluation_id: UUID,
    body: FeedbackRequest,
    request: Request,
    user: User = Depends(get_current_user),
) -> dict[str, Any]:
    """Thumbs up / down on an answer. Only the user who asked may rate it."""
    if body.rating not in (-1, 0, 1):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "rating must be -1, 0 or 1")
    db: AsyncSession = request.state.db
    row = await request.app.state.eval_service.set_feedback(
        db, evaluation_id, user.id, rating=body.rating, comment=body.comment,
    )
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Evaluation not found")
    await db.commit()
    return {"id": str(row.id), "feedback": row.feedback}


@quality_router.get("/admin/quality/summary")
async def quality_summary(
    request: Request,
    days: int = 7,
    user: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Headline quality numbers, daily trend, flag + guardrail breakdowns."""
    repo = QualityRepository(request.state.db)
    d = _window(days)
    settings = request.app.state.settings
    return {
        "window_days": d,
        "summary": await repo.summary(d),
        "daily": await repo.daily(d),
        "flags": await repo.flag_counts(d),
        "unanswered": await repo.unanswered(d),
        "guardrails": await repo.guardrail_counts(d),
        "config": {
            "evals_enabled": settings.evals.enabled,
            "llm_judge": settings.evals.llm_judge,
            "judge_sample_rate": settings.evals.judge_sample_rate,
            "low_score_threshold": settings.evals.low_score_threshold,
            "guardrails_enabled": settings.guardrails.enabled,
            "prompt_injection": settings.guardrails.prompt_injection,
            "evidence_injection": settings.guardrails.evidence_injection,
        },
    }


@quality_router.get("/admin/quality/evaluations")
async def list_evaluations(
    request: Request,
    days: int = 7,
    flag: str | None = None,
    feedback: int | None = None,
    review: bool = False,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(require_role("admin")),
) -> list[dict[str, Any]]:
    rows = await QualityRepository(request.state.db).list_evaluations(
        days=_window(days),
        flag=flag,
        feedback=feedback,
        only_review=review,
        limit=max(1, min(limit, 200)),
        offset=max(0, offset),
    )
    return _present(rows, request.app.state.settings, hide_text=("query", "answer", "feedback_comment"))


@quality_router.get("/admin/quality/guardrail-events")
async def list_guardrail_events(
    request: Request,
    days: int = 7,
    limit: int = 50,
    offset: int = 0,
    user: User = Depends(require_role("admin")),
) -> list[dict[str, Any]]:
    rows = await QualityRepository(request.state.db).list_guardrail_events(
        days=_window(days), limit=max(1, min(limit, 200)), offset=max(0, offset),
    )
    return _present(rows, request.app.state.settings, hide_text=("query_preview",))


class _RevealRequest(BaseModel):
    pseudonym: str = Field(pattern=r"^u-[0-9a-f]{8}$")
    reason: str = Field(min_length=10, max_length=500)


@quality_router.post("/admin/privacy/reveal")
async def reveal_identity(
    body: _RevealRequest, request: Request, admin: User = Depends(require_role("admin")),
) -> dict[str, Any]:
    """Look up who a pseudonym is. A reason is required and recorded."""
    from app import privacy
    from app.api.ratelimit import enforce_action_limit
    from app.repositories.audit import AuditRepository

    await enforce_action_limit(
        request, f"reveal:{admin.id}", limit=10, window_seconds=3600, what="identity look-ups",
    )
    db: AsyncSession = request.state.db
    user = await privacy.reveal(db, request.app.state.settings, body.pseudonym)
    # Recorded whether or not it resolves: the attempt is what matters.
    await AuditRepository(db).record(
        admin.id, "privacy_reveal", f"pseudonyms/{body.pseudonym}",
        {"reason": body.reason.strip(), "found": user is not None},
    )
    await db.commit()
    if user is None:
        raise HTTPException(status_code=404, detail="No user has that pseudonym")
    return {"pseudonym": body.pseudonym, "id": str(user.id), "email": user.email, "name": user.name}
