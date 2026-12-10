"""Enumerations shared across layers."""

from __future__ import annotations

from enum import Enum

from config.constants import LANGUAGE_LABELS, SUPPORTED_LANGUAGES


class Language(str, Enum):
    EN = "en"
    FR = "fr"
    AR = "ar"

    @property
    def label(self) -> str:
        return LANGUAGE_LABELS.get(self.value, self.value)

    @classmethod
    def values(cls) -> tuple[str, ...]:
        return SUPPORTED_LANGUAGES

    @classmethod
    def coerce(cls, value: str | None, default: "Language" = None) -> "Language":
        default = default or cls.EN
        try:
            return cls(value)
        except ValueError:
            return default


class MessageRole(str, Enum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"


class DocumentStatus(str, Enum):
    PENDING = "pending"
    PROCESSING = "processing"
    INDEXED = "indexed"
    FAILED = "failed"


class ToastKind(str, Enum):
    INFO = "info"
    SUCCESS = "success"
    WARNING = "warning"
    ERROR = "error"
