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


class CredentialReentryRequiredError(DomainError):
    """The server URL changed but the stored credential was kept via the sentinel."""

    def __init__(
        self,
        detail: str = "The server URL changed: re-enter the credential for the new server.",
    ) -> None:
        super().__init__(detail)


class SourceAwaitingApprovalError(ConflictError):
    def __init__(self, detail: str = "This source is awaiting approval by an administrator") -> None:
        super().__init__(detail)


class SourceGovernanceError(DomainError):
    """A governance rule (classification, steward) refuses this change."""

    status_code = 422


# --- Project invariants ----------------------------------------------------


class ProjectNotFoundError(NotFoundError):
    def __init__(self, detail: str = "Project not found") -> None:
        super().__init__(detail)


class ProjectAccessDeniedError(DomainError):
    """A non-admin tried to change a project they aren't an editing member of."""

    status_code = 403

    def __init__(self, detail: str = "Only admins and members of this project can change it") -> None:
        super().__init__(detail)


# --- Conversation invariants -----------------------------------------------


class ConversationNotFoundError(NotFoundError):
    def __init__(self, detail: str = "Conversation not found") -> None:
        super().__init__(detail)


class MessageNotFoundError(NotFoundError):
    def __init__(self, detail: str = "Message not found") -> None:
        super().__init__(detail)


# --- Invitation invariants -------------------------------------------------


class InvitationNotFoundError(NotFoundError):
    def __init__(self, detail: str = "Invitation not found") -> None:
        super().__init__(detail)


class InvalidInvitationError(NotFoundError):
    """The token does not resolve to any invitation."""

    def __init__(self, detail: str = "This invitation link is not valid") -> None:
        super().__init__(detail)


class InvitationAlreadyAcceptedError(DomainError):
    def __init__(self, detail: str = "That invitation was already accepted") -> None:
        super().__init__(detail)


class InvitationInactiveError(DomainError):
    def __init__(self, detail: str = "This invitation is no longer active") -> None:
        super().__init__(detail)


class InvitationExpiredError(DomainError):
    def __init__(self, detail: str = "This invitation has expired") -> None:
        super().__init__(detail)


# --- API key invariants ----------------------------------------------------


class ApiKeyNotFoundError(NotFoundError):
    def __init__(self, detail: str = "API key not found") -> None:
        super().__init__(detail)
