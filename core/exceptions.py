"""Application error hierarchy with user-safe messages."""

from __future__ import annotations


class AppError(Exception):
    """Base class for expected, user-presentable errors."""


class ConfigError(AppError):
    """Invalid or missing configuration."""


class ValidationError(AppError):
    """User-provided input failed validation."""


class DatabaseError(AppError):
    """Persistence layer failure."""


class AIError(AppError):
    """AI provider call failed."""


class AuthenticationError(AIError):
    """API key missing or rejected."""


class RateLimitError(AIError):
    """Provider throttled the request."""


class TranscriptionError(AppError):
    """Audio recording or speech-to-text failed."""


class KnowledgeBaseError(AppError):
    """Document parsing or vector search failed."""


class DuplicateQuestionError(KnowledgeBaseError):
    """A manual interview question is too similar to an existing one."""

    def __init__(self, message: str, existing_title: str = "") -> None:
        super().__init__(message)
        self.existing_title = existing_title


def to_user_message(exc: BaseException) -> str:
    """Map exceptions to a concise, user-facing message (no tracebacks)."""
    if isinstance(exc, AppError):
        return str(exc) or exc.__class__.__name__
    if isinstance(exc, (ConnectionError, TimeoutError, OSError)):
        return "Network error — check your connection and API endpoint."
    return f"Unexpected error: {exc.__class__.__name__}"
