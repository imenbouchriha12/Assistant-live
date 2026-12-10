"""GUI-independent speech-to-text orchestration.

Two entry points are exposed:

* ``start_live`` returns a :class:`LiveSession` that streams microphone audio to
  the xAI WebSocket endpoint and reports partial/final segments through
  callbacks (invoked on the background loop).
* ``transcribe_file`` sends a recorded/imported audio file to ``POST /v1/stt``
  and maps the response into :class:`TranscriptionResult`.

Both rely on ``GrokClient`` for credentials and transport; nothing here imports
Qt, so the module can be unit tested headlessly.
"""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Any, Callable

from ai.grok_client import GrokClient
from config.settings import SettingsManager
from core.exceptions import TranscriptionError
from transcription.models import LiveUpdate, TranscriptWord, TranscriptionResult
from transcription.segmenting import segments_from_words
from transcription.streaming import BatchLiveSession, LiveSession, StreamingConfig

logger = logging.getLogger(__name__)


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class TranscriptionService:
    def __init__(self, client: GrokClient, settings: SettingsManager) -> None:
        self._client = client
        self._settings = settings

    # -- configuration -----------------------------------------------------
    @property
    def language(self) -> str:
        value = (self._settings.get_str("stt.language") or "auto").strip().lower()
        return value or "auto"

    def _model(self) -> str:
        return self._settings.get_str("stt.model") or "grok-voice-transcribe-2.0"

    def _diarize(self) -> bool:
        return self._settings.get_bool("stt.diarize", True)

    def live_config(self) -> StreamingConfig:
        smart_turn = self._settings.get_float("stt.smart_turn", 0.6)
        return StreamingConfig(
            model=self._model(),
            language=None if self.language == "auto" else self.language,
            diarize=self._diarize(),
            endpointing_ms=max(0, min(5000, self._settings.get_int("stt.endpointing_ms", 500))),
            smart_turn=max(0.0, min(1.0, smart_turn)),
            smart_turn_timeout_ms=max(
                1, min(5000, self._settings.get_int("stt.smart_turn_timeout_ms", 3000))
            ),
        )

    # -- live streaming ----------------------------------------------------
    def start_live(
        self,
        loop: asyncio.AbstractEventLoop,
        on_update: Callable[[LiveUpdate], None],
        on_error: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
        source_rate: int = 16000,
        source_channels: int = 1,
    ) -> LiveSession | BatchLiveSession:
        style = self._client.stt_style
        if style == "none":
            raise TranscriptionError(
                "Live transcription is not available for this provider. "
                "Choose Groq or xAI in Settings."
            )
        config = self.live_config()
        if style == "xai":
            session: LiveSession | BatchLiveSession = LiveSession(
                client=self._client,
                config=config,
                loop=loop,
                on_update=on_update,
                on_error=on_error,
                on_close=on_close,
                source_rate=source_rate,
                source_channels=source_channels,
            )
        else:
            session = BatchLiveSession(
                client=self._client,
                config=config,
                loop=loop,
                on_update=on_update,
                on_error=on_error,
                on_close=on_close,
                source_rate=source_rate,
                source_channels=source_channels,
            )
        logger.debug(
            "Starting live transcription (style=%s, model=%s, language=%s, diarize=%s)",
            style,
            self._model(),
            self.language,
            self._diarize(),
        )
        session.start()
        return session

    # -- file transcription ------------------------------------------------
    async def transcribe_file(
        self,
        audio_path: Path,
        language: str | None = None,
        diarize: bool | None = None,
    ) -> TranscriptionResult:
        path = Path(audio_path)
        resolved = (language or self.language or "auto").strip().lower()
        if resolved == "auto":
            resolved = ""
        logger.debug("Transcribing %s with model=%s", path.name, self._model())
        result = await self._client.stt_file(
            path,
            model=self._model(),
            language=resolved or None,
            diarize=self._diarize() if diarize is None else diarize,
        )

        words: list[TranscriptWord] = []
        for item in result.words:
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            start = round(_as_float(item.get("start"), 0.0), 3)
            speaker = item.get("speaker")
            words.append(
                TranscriptWord(
                    text=text,
                    start=start,
                    end=round(max(start, _as_float(item.get("end"), start)), 3),
                    speaker=int(speaker) if isinstance(speaker, int) else None,
                )
            )

        segments = segments_from_words(
            result.text,
            words,
            start=words[0].start if words else 0.0,
            duration=max(
                0.0,
                result.duration - (words[0].start if words else 0.0),
            ),
            multi_speaker=True,
        )
        return TranscriptionResult(
            text=result.text,
            language=result.language,
            duration=result.duration,
            words=words,
            segments=segments,
        )
