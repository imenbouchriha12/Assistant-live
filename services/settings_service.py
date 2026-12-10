"""Qt-facing settings facade with change signals."""

from __future__ import annotations

import os

from PySide6.QtCore import QObject, Signal

from config.constants import (
    DEFAULT_AI_MAX_RETRIES,
    DEFAULT_AI_TIMEOUT,
    DEFAULT_PROVIDER,
    SUPPORTED_LANGUAGES,
    provider_spec,
)
from config.settings import SettingsManager
from core.security import SecretStore, mask_secret


class AppSettings(QObject):
    changed = Signal(str, object)
    api_key_changed = Signal(bool)

    def __init__(self, settings: SettingsManager, secrets: SecretStore) -> None:
        super().__init__()
        self._settings = settings
        self._secrets = secrets

    # -- generic -----------------------------------------------------------
    def get(self, key: str, default=None):
        return self._settings.get(key, default)

    def get_str(self, key: str, default: str = "") -> str:
        return self._settings.get_str(key, default)

    def get_int(self, key: str, default: int = 0) -> int:
        return self._settings.get_int(key, default)

    def get_float(self, key: str, default: float = 0.0) -> float:
        return self._settings.get_float(key, default)

    def get_bool(self, key: str, default: bool = False) -> bool:
        return self._settings.get_bool(key, default)

    def set(self, key: str, value) -> None:
        self._settings.set(key, value)
        self.changed.emit(key, value)
        if key in {"ai.provider", "ai.base_url"}:
            self.api_key_changed.emit(self.ai_ready)

    def update(self, values: dict) -> None:
        self._settings.update(values)
        for key, value in values.items():
            self.changed.emit(key, value)
        if "ai.provider" in values or "ai.base_url" in values:
            self.api_key_changed.emit(self.ai_ready)

    # -- provider ----------------------------------------------------------
    @property
    def provider(self) -> str:
        value = self._settings.get_str("ai.provider", DEFAULT_PROVIDER).strip().lower()
        return value or DEFAULT_PROVIDER

    @property
    def provider_spec(self):
        return provider_spec(self.provider)

    @property
    def requires_api_key(self) -> bool:
        return bool(self.provider_spec.requires_key)

    @property
    def ai_ready(self) -> bool:
        return self.has_api_key or not self.requires_api_key

    # -- API key -----------------------------------------------------------
    def _secret_name(self, provider: str | None = None) -> str:
        return provider_spec(provider or self.provider).secret_name

    def _env_var(self, provider: str | None = None) -> str:
        return provider_spec(provider or self.provider).env_var

    def api_key_for(self, provider: str | None = None) -> str | None:
        return self._secrets.resolve(self._secret_name(provider), self._env_var(provider))

    @property
    def api_key(self) -> str | None:
        return self.api_key_for()

    @property
    def has_api_key(self) -> bool:
        return bool(self.api_key)

    def has_api_key_for(self, provider: str | None = None) -> bool:
        return bool(self.api_key_for(provider))

    def api_key_source_for(self, provider: str | None = None) -> str:
        if self._secrets.has_secret(self._secret_name(provider)):
            return "stored"
        if os.environ.get(self._env_var(provider)):
            return "environment"
        return ""

    @property
    def api_key_source(self) -> str:
        return self.api_key_source_for()

    def masked_api_key_for(self, provider: str | None = None) -> str:
        return mask_secret(self.api_key_for(provider))

    @property
    def masked_api_key(self) -> str:
        return self.masked_api_key_for()

    def set_api_key(self, value: str | None, provider: str | None = None) -> None:
        cleaned = (value or "").strip()
        self._secrets.set_secret(self._secret_name(provider), cleaned or None)
        self.api_key_changed.emit(self.ai_ready)

    # -- typed getters -----------------------------------------------------
    @property
    def language(self) -> str:
        value = self._settings.get_str("ui.language", "en")
        return value if value in SUPPORTED_LANGUAGES else "en"

    def set_language(self, language: str) -> None:
        if language in SUPPORTED_LANGUAGES:
            self.set("ui.language", language)

    @property
    def base_url(self) -> str:
        return self._settings.get_str("ai.base_url").rstrip("/")

    @property
    def model(self) -> str:
        return self._settings.get_str("ai.model")

    @property
    def stt_model(self) -> str:
        return self._settings.get_str("stt.model")

    @property
    def response_language(self) -> str:
        value = self._settings.get_str("ai.language", "fr")
        return value if value in SUPPORTED_LANGUAGES else "fr"

    @property
    def timeout(self) -> float:
        return self._settings.get_float("ai.timeout", DEFAULT_AI_TIMEOUT)

    @property
    def max_retries(self) -> int:
        return max(0, self._settings.get_int("ai.max_retries", DEFAULT_AI_MAX_RETRIES))

    @property
    def auto_answer(self) -> bool:
        return self._settings.get_bool("copilot.auto_answer", True)

    def set_auto_answer(self, enabled: bool) -> None:
        self.set("copilot.auto_answer", bool(enabled))
