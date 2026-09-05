"""Domain errors raised by repositories.

Repositories are HTTP-agnostic: they raise these when an invariant is violated,
and a single exception handler in ``app.main`` maps them to HTTP responses. This
keeps the seam clean -- the web layer never leaks into the data layer, and tests
assert on the domain error directly (``pytest.raises(LastAdminError)``) without
going through FastAPI.
"""

from __future__ import annotations


class DomainError(Exception):
    """Base for invariant violations. ``status_code`` drives the HTTP mapping."""

    status_code: int = 400

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


class NotFoundError(DomainError):
    status_code = 404


class ConflictError(DomainError):
    status_code = 409


# --- User invariants -------------------------------------------------------


class UserNotFoundError(NotFoundError):
    def __init__(self, detail: str = "User not found") -> None:
        super().__init__(detail)


class EmailExistsError(ConflictError):
    def __init__(self, detail: str = "A user with that email already exists") -> None:
        super().__init__(detail)


class LastAdminError(DomainError):
    """Removing or demoting this user would leave the instance with no admin."""


class SelfDeleteError(DomainError):
    """A user tried to delete their own account."""


# --- Source invariants -----------------------------------------------------


class SourceNotFoundError(NotFoundError):
    def __init__(self, detail: str = "Source not found") -> None:
        super().__init__(detail)


class SyncInProgressError(ConflictError):
    def __init__(self, detail: str = "Sync already in progress") -> None:
        super().__init__(detail)
