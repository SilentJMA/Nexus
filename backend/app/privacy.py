"""Pseudonyms for administrator views.

When ``privacy.pseudonymize_admin_views`` is on, pages that put a person next
to what they asked (Quality, guardrail events, the audit log, the cost
breakdown) show ``u-1a2b3c4d`` instead of an e-mail address. An administrator
can look up who that is only by giving a reason, which is recorded.

Interface:

- ``pseudonymizer(settings) -> Pseudonymizer`` with ``.enabled``,
  ``.name(user_id)``, ``.label(user_id, email)`` (pseudonym when on, the
  address when off) and ``.scrub(details)`` for audit details.
- ``check_startup(settings)`` — refuses to start when the flag is on and the
  ``PRIVACY_PEPPER`` secret is missing.
- ``await reveal(db, settings, pseudonym) -> User | None``.

The pseudonym is ``u-`` plus the first 8 hex characters of
HMAC-SHA256(PRIVACY_PEPPER, user id): stable, different per user, and not
derivable from the address.
"""

from __future__ import annotations

import hashlib
import hmac
import os
import re
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import User

_EMAIL = re.compile(r"[^@\s]+@[^@\s]+\.[^@\s]+")
# Audit detail keys that hold what a person typed.
_FREE_TEXT_KEYS = ("query", "question", "comment")
HIDDEN = "[hidden]"


def _pepper() -> str:
    return os.environ.get("PRIVACY_PEPPER", "").strip()


@dataclass(frozen=True)
class Pseudonymizer:
    enabled: bool
    pepper: str = ""

    def name(self, user_id: UUID | str) -> str:
        digest = hmac.new(self.pepper.encode(), str(user_id).encode(), hashlib.sha256).hexdigest()
        return f"u-{digest[:8]}"

    def label(self, user_id: UUID | str | None, email: str | None) -> str | None:
        """What an administrator view shows for this user (None: no user)."""
        if user_id is None:
            return None
        return self.name(user_id) if self.enabled else email

    def scrub(self, details: dict[str, Any] | None) -> dict[str, Any]:
        """Audit details without addresses or typed text (unchanged when off)."""
        details = dict(details or {})
        if not self.enabled:
            return details
        clean: dict[str, Any] = {}
        for key, value in details.items():
            if key in _FREE_TEXT_KEYS:
                continue
            if isinstance(value, str) and _EMAIL.search(value):
                clean[key] = HIDDEN
            else:
                clean[key] = value
        return clean


def pseudonymizer(settings: Any) -> Pseudonymizer:
    return Pseudonymizer(enabled=bool(settings.privacy.pseudonymize_admin_views), pepper=_pepper())


def check_startup(settings: Any) -> None:
    if settings.privacy.pseudonymize_admin_views and not _pepper():
        raise RuntimeError(
            "privacy.pseudonymize_admin_views is on but PRIVACY_PEPPER is not set. "
            "Add a long random value to .env (./setup.sh generates one) and restart. "
            "Changing it later changes every pseudonym."
        )


async def reveal(db: AsyncSession, settings: Any, pseudonym: str) -> User | None:
    """The user behind a pseudonym, or None."""
    p = pseudonymizer(settings)
    wanted = pseudonym.strip().lower()
    for user in (await db.execute(select(User))).scalars():
        if hmac.compare_digest(p.name(user.id), wanted):
            return user
    return None
