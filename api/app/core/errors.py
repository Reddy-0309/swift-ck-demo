"""Typed errors with stable machine codes. One handler maps them to HTTP."""

from __future__ import annotations


class DomainError(Exception):
    status = 400
    code = "bad_request"
    #: Commit the transaction anyway (for example to keep the audit entry of a failed sign-in).
    persist = False

    def __init__(self, message: str, *, code: str | None = None, persist: bool = False) -> None:
        super().__init__(message)
        self.message = message
        self.code = code or self.code
        self.persist = persist
        self.headers: dict[str, str] = {}


class Unauthenticated(DomainError):
    status, code = 401, "unauthenticated"


class Forbidden(DomainError):
    status, code = 403, "forbidden"


class NotFound(DomainError):
    status, code = 404, "not_found"


class Conflict(DomainError):
    status, code = 409, "conflict"


class Invalid(DomainError):
    status, code = 422, "invalid"


class Unavailable(DomainError):
    status, code = 503, "unavailable"


class TooManyRequests(DomainError):
    status, code = 429, "too_many_requests"

    def __init__(self, message: str, *, retry_after: int, persist: bool = False) -> None:
        super().__init__(message, persist=persist)
        self.headers = {"Retry-After": str(max(1, retry_after))}
