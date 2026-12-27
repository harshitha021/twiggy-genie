"""Domain errors. Each carries a stable machine code so REST, MCP and the agent can all react to it."""
from __future__ import annotations


class DomainError(Exception):
    status = 400
    code = "BAD_REQUEST"

    def __init__(self, message: str, *, code: str | None = None, details: dict | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        self.details = details or {}

    def to_dict(self) -> dict:
        return {"code": self.code, "message": self.message, **({"details": self.details} if self.details else {})}


class ValidationFailed(DomainError):
    status = 422
    code = "INVALID_ARGUMENTS"


class NotFound(DomainError):
    status = 404
    code = "NOT_FOUND"


class Unauthorized(DomainError):
    status = 401
    code = "UNAUTHORIZED"


class Conflict(DomainError):
    status = 409
    code = "CONFLICT"


class PolicyViolation(DomainError):
    """A safety / business guardrail refused the action (allergen, diet, closed restaurant...)."""

    status = 422
    code = "POLICY_VIOLATION"


class RateLimited(DomainError):
    status = 429
    code = "RATE_LIMITED"
