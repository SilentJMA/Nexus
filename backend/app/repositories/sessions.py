"""Browser sessions and single-use sign-in states.

A session is identified by a random 256-bit token that only the browser holds
(in an HttpOnly cookie); the database stores its SHA-256, so a copy of the
table cannot be replayed. ``resolve`` is the whole policy: absolute lifetime,
idle timeout, and the sliding "last seen" stamp.

Methods ``flush`` but never ``commit``; the caller owns the unit of work.
"""

from __future__ import annotations

import hashlib
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import LoginState, User, UserSession

# How often an active session's last_seen_at is written.
TOUCH_INTERVAL = timedelta(minutes=1)
LOGIN_STATE_TTL = timedelta(minutes=10)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def token_id(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@dataclass(frozen=True)
class ResolvedSession:
    user: User
    session_id: str
    touched: bool   # last_seen_at was updated; the caller should commit


class SessionsRepository:
    def __init__(self, db: AsyncSession, now: Any = utcnow) -> None:
        self._db = db
        self._now = now

    # --- sessions -----------------------------------------------------------

    async def create(
        self, user_id: UUID, *, max_hours: float, ip: str | None, user_agent: str | None,
    ) -> str:
        """Start a session; returns the token to put in the cookie."""
        token = secrets.token_urlsafe(32)
        now = self._now()
        self._db.add(UserSession(
            id=token_id(token), user_id=user_id, created_at=now, last_seen_at=now,
            expires_at=now + timedelta(hours=max_hours),
            ip=(ip or "")[:45] or None, user_agent=(user_agent or "")[:256] or None,
        ))
        await self._db.flush()
        return token

    async def resolve(self, token: str, *, idle_minutes: float) -> ResolvedSession | None:
        """The user behind a cookie token, or None if it is unknown or timed out."""
        sid = token_id(token)
        row = (await self._db.execute(
            select(UserSession, User).join(User, User.id == UserSession.user_id).where(UserSession.id == sid)
        )).first()
        if row is None:
            return None
        session, user = row
        now = self._now()
        if now >= session.expires_at or now - session.last_seen_at > timedelta(minutes=idle_minutes):
            await self._db.execute(delete(UserSession).where(UserSession.id == sid))
            await self._db.flush()
            return None
        touched = now - session.last_seen_at >= TOUCH_INTERVAL
        if touched:
            await self._db.execute(update(UserSession).where(UserSession.id == sid).values(last_seen_at=now))
            await self._db.flush()
        return ResolvedSession(user=user, session_id=sid, touched=touched)

    async def revoke(self, token: str) -> bool:
        result = await self._db.execute(delete(UserSession).where(UserSession.id == token_id(token)))
        await self._db.flush()
        return bool(result.rowcount)

    async def revoke_by_prefix(self, prefix: str) -> UUID | None:
        """Revoke the one session whose id starts with ``prefix``; returns its user."""
        rows = (await self._db.execute(
            select(UserSession.id, UserSession.user_id).where(UserSession.id.like(f"{prefix}%")).limit(2)
        )).all()
        if len(rows) != 1:
            return None
        await self._db.execute(delete(UserSession).where(UserSession.id == rows[0].id))
        await self._db.flush()
        return rows[0].user_id

    async def revoke_for_user(self, user_id: UUID) -> int:
        result = await self._db.execute(delete(UserSession).where(UserSession.user_id == user_id))
        await self._db.flush()
        return int(result.rowcount or 0)

    async def list_active(self) -> list[dict[str, Any]]:
        now = self._now()
        rows = (await self._db.execute(
            select(UserSession, User.email)
            .join(User, User.id == UserSession.user_id)
            .where(UserSession.expires_at > now)
            .order_by(UserSession.last_seen_at.desc())
        )).all()
        return [
            {
                "id": s.id[:16], "user": email,
                "created_at": s.created_at.isoformat(), "last_seen_at": s.last_seen_at.isoformat(),
                "expires_at": s.expires_at.isoformat(), "ip": s.ip,
            }
            for s, email in rows
        ]

    async def purge_expired(self, *, idle_minutes: float) -> int:
        now = self._now()
        gone = await self._db.execute(delete(UserSession).where(
            (UserSession.expires_at <= now)
            | (UserSession.last_seen_at < now - timedelta(minutes=idle_minutes))
        ))
        await self._db.execute(delete(LoginState).where(LoginState.expires_at <= now))
        await self._db.flush()
        return int(gone.rowcount or 0)

    # --- sign-in states (state, nonce, PKCE verifier) --------------------------

    async def remember_login(self, state: str, *, nonce: str, code_verifier: str) -> None:
        now = self._now()
        self._db.add(LoginState(
            id=token_id(state), nonce=nonce, code_verifier=code_verifier,
            created_at=now, expires_at=now + LOGIN_STATE_TTL,
        ))
        await self._db.flush()

    async def take_login(self, state: str) -> LoginState | None:
        """Consume a sign-in state. Single use: a second call returns None."""
        row = (await self._db.execute(
            delete(LoginState).where(LoginState.id == token_id(state)).returning(
                LoginState.nonce, LoginState.code_verifier, LoginState.expires_at,
            )
        )).first()
        await self._db.flush()
        if row is None or self._now() >= row.expires_at:
            return None
        return LoginState(id="", nonce=row.nonce, code_verifier=row.code_verifier, expires_at=row.expires_at)
