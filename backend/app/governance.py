"""Source governance: who answers for a source, how sensitive it is, and
whether an administrator has approved indexing it.

Interface:

- ``CLASSIFICATIONS`` — ``public < internal < confidential < restricted``.
- ``awaiting_approval(source, governance)`` — must this source not be synced yet?
- ``approval_problem(source, governance)`` — why it cannot be approved, or None.
- ``creation_problem(classification, steward_email, governance)`` — why a new
  source is refused, or None.

``governance`` is ``settings.governance``. With ``require_source_approval``
off, nothing here restricts anything.
"""

from __future__ import annotations

from typing import Any

CLASSIFICATIONS = ("public", "internal", "confidential", "restricted")
AWAITING_APPROVAL = "Awaiting approval by an administrator"


def rank(classification: str | None) -> int:
    try:
        return CLASSIFICATIONS.index(classification or "internal")
    except ValueError:
        return len(CLASSIFICATIONS)   # unknown counts as the most sensitive


def awaiting_approval(source: Any, governance: Any) -> bool:
    return bool(governance.require_source_approval) and source.approved_at is None


def exceeds_maximum(classification: str | None, governance: Any) -> bool:
    return rank(classification) > rank(governance.max_classification)


def approval_problem(source: Any, governance: Any) -> str | None:
    if exceeds_maximum(source.classification, governance):
        return (
            f"This source is classified '{source.classification}', above the highest level this "
            f"installation may index ('{governance.max_classification}')."
        )
    if governance.require_source_approval and not (source.steward_email or "").strip():
        return "Name a steward (the person responsible for this content) before approving."
    return None


def creation_problem(classification: str, steward_email: str | None, governance: Any) -> str | None:
    if classification not in CLASSIFICATIONS:
        return f"Classification must be one of: {', '.join(CLASSIFICATIONS)}."
    if governance.require_source_approval and not (steward_email or "").strip():
        return "A steward e-mail is required: who is responsible for this content?"
    return None
