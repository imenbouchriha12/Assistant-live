"""Lightweight translation layer with runtime language switching.

Translations live in ``config/locales/<lang>.json`` as flat key/value maps.
Widgets expose ``retranslate()`` and the main window fans out language
changes to every page and shared chrome.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from PySide6.QtCore import QObject, Signal

from config import paths
from config.constants import RTL_LANGUAGES, SUPPORTED_LANGUAGES

logger = logging.getLogger(__name__)


class Translator(QObject):
    language_changed = Signal(str)

    def __init__(self, locale_dir=None, language: str = "en") -> None:
        super().__init__()
        self._dir = locale_dir or paths.locale_dir()
        self._catalogues: dict[str, dict[str, str]] = {}
        self._language = language if language in SUPPORTED_LANGUAGES else "en"
        self._load_catalogues()

    def _load_catalogues(self) -> None:
        for lang in SUPPORTED_LANGUAGES:
            path = self._dir / f"{lang}.json"
            try:
                self._catalogues[lang] = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError) as exc:
                logger.error("Failed to load locale %s: %s", lang, exc)
                self._catalogues[lang] = {}

    @property
    def language(self) -> str:
        return self._language

    @property
    def is_rtl(self) -> bool:
        return self._language in RTL_LANGUAGES

    def set_language(self, language: str) -> bool:
        if language not in SUPPORTED_LANGUAGES or language == self._language:
            return False
        self._language = language
        self.language_changed.emit(language)
        return True

    def tr(self, key: str, **params: Any) -> str:
        catalogue = self._catalogues.get(self._language, {})
        text = catalogue.get(key)
        if text is None:
            text = self._catalogues.get("en", {}).get(key, key)
        if params:
            try:
                return text.format(**params)
            except (KeyError, IndexError, ValueError):
                return text
        return text

    def __call__(self, key: str, **params: Any) -> str:
        return self.tr(key, **params)


_translator: Translator | None = None


def translator() -> Translator:
    """Process-wide translator instance."""
    global _translator
    if _translator is None:
        _translator = Translator()
    return _translator
