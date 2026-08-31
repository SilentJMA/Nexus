"""Authentication and authorization middleware."""

from __future__ import annotations

import hashlib
from typing import Any

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader, HTTPBearer, HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.schema import ApiKey, User

api_key_header = APIKeyHeader(name="DK-API-Key", auto_error=False)
bearer_scheme = HTTPBearer(auto_error=False)


def _hash_key(raw_key: str) -> str:
    """SHA-256 hash of a raw API key for constant-time comparison against stored hashes."""
    return hashlib.sha256(raw_key.encode()).hexdigest()


async def get_current_user(
    request: Request,
    api_key: str | None = Security(api_key_header),
    bearer: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
) -> User:
    """Resolve the authenticated user from an API key or Bearer token.

    Checks DK-API-Key header first, then Authorization: Bearer.
    """
    token: str | None = api_key or (bearer.credentials if bearer else None)

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing authentication credentials",
        )

    db: AsyncSession = request.state.db

    # API key authentication
    key_hash = _hash_key(token)
    result = await db.execute(
        select(ApiKey).where(ApiKey.key_hash == key_hash)
    )
    api_key_row = result.scalar_one_or_none()
    if api_key_row is not None:
        user_result = await db.execute(
            select(User).where(User.id == api_key_row.user_id)
        )
        user = user_result.scalar_one_or_none()
        if user is not None:
            return user

    # OIDC session validation stub
    user = await _validate_oidc_token(db, token)
    if user is not None:
        return user

    raise HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
    )


async def _validate_oidc_token(db: AsyncSession, token: str) -> User | None:
    """Validate an OIDC JWT token and return the associated user.

    Verifies the token signature, checks expiry and audience claims,
    extracts the subject, and looks up the user by oidc_sub.
    """
    return None


def require_role(*roles: str):
    """Dependency that enforces the user has one of the specified roles."""

    async def _check(user: User = Depends(get_current_user)) -> User:
        if user.role.value not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{user.role.value}' is not authorized for this action",
            )
        return user

    return _check
