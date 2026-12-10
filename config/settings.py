"""JSON-backed user preferences with atomic writes.

Only non-sensitive preferences live here; API credentials go through
``core.security.SecretStore`` (encrypted at rest).
"""

from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

from config import paths
from config.constants import (
    DEFAULT_AI_MAX_RETRIES,
    DEFAULT_AI_TIMEOUT,
    DEFAULT_API_BASE,
    DEFAULT_CHUNK_OVERLAP,
    DEFAULT_CHUNK_SIZE,
    DEFAULT_MAX_TOKENS,
    DEFAULT_MODEL,
    DEFAULT_PROVIDER,
    DEFAULT_QA_MATCH_THRESHOLD,
    DEFAULT_STT_ENDPOINTING_MS,
    DEFAULT_STT_LANGUAGE,
    DEFAULT_STT_MODEL,
    DEFAULT_STT_SMART_TURN,
    DEFAULT_STT_SMART_TURN_TIMEOUT_MS,
    DEFAULT_TEMPERATURE,
    DEFAULT_TOP_K,
)

logger = logging.getLogger(__name__)

DEFAULTS: dict[str, Any] = {
    "ui.language": "en",
    "ai.provider": DEFAULT_PROVIDER,
    "ai.base_url": DEFAULT_API_BASE,
    "ai.model": DEFAULT_MODEL,
    "ai.temperature": DEFAULT_TEMPERATURE,
    "ai.max_tokens": DEFAULT_MAX_TOKENS,
    "ai.timeout": DEFAULT_AI_TIMEOUT,
    "ai.max_retries": DEFAULT_AI_MAX_RETRIES,
    "ai.language": "fr",
    "stt.model": DEFAULT_STT_MODEL,
    "stt.device": "",
    "stt.language": DEFAULT_STT_LANGUAGE,
    "stt.diarize": True,
    "stt.endpointing_ms": DEFAULT_STT_ENDPOINTING_MS,
    "stt.smart_turn": DEFAULT_STT_SMART_TURN,
    "stt.smart_turn_timeout_ms": DEFAULT_STT_SMART_TURN_TIMEOUT_MS,
    "kb.chunk_size": DEFAULT_CHUNK_SIZE,
    "kb.chunk_overlap": DEFAULT_CHUNK_OVERLAP,
    "kb.top_k": DEFAULT_TOP_K,
    "qa.match_threshold": DEFAULT_QA_MATCH_THRESHOLD,
    "copilot.auto_answer": True,
}


class SettingsManager:
    """Thread-safe key/value store persisted as JSON."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or paths.settings_file()
        self._lock = threading.RLock()
        self._data: dict[str, Any] = dict(DEFAULTS)
        self._load()

    def _load(self) -> None:
        try:
            if self._path.exists():
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                if isinstance(raw, dict):
                    # Unknown keys are preserved to stay forward-compatible.
                    self._data.update(raw)
        except (OSError, ValueError) as exc:
            logger.warning("Could not read settings (%s); using defaults", exc)

    def _save(self) -> None:
        tmp = self._path.with_suffix(".json.tmp")
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            tmp.write_text(
                json.dumps(self._data, indent=2, ensure_ascii=False), encoding="utf-8"
            )
            os.replace(tmp, self._path)
        except OSError as exc:
            logger.error("Could not persist settings: %s", exc)

    def get(self, key: str, default: Any = None) -> Any:
        with self._lock:
            return self._data.get(key, default if default is not None else DEFAULTS.get(key))

    def get_str(self, key: str, default: str = "") -> str:
        value = self.get(key)
        return str(value) if value is not None else default

    def get_int(self, key: str, default: int = 0) -> int:
        try:
            return int(self.get(key, default))
        except (TypeError, ValueError):
            return default

    def get_float(self, key: str, default: float = 0.0) -> float:
        try:
            return float(self.get(key, default))
        except (TypeError, ValueError):
            return default

    def get_bool(self, key: str, default: bool = False) -> bool:
        value = self.get(key)
        if isinstance(value, bool):
            return value
        if isinstance(value, str):
            return value.strip().lower() in {"1", "true", "yes", "on"}
        return bool(value) if value is not None else default

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self._data[key] = value
            self._save()

    def update(self, values: dict[str, Any]) -> None:
        with self._lock:
            self._data.update(values)
            self._save()

    def as_dict(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._data)
