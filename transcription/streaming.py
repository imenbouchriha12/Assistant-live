"""Streaming client for the xAI realtime speech-to-text WebSocket.

Runs entirely on a background asyncio loop. The UI pushes captured PCM through
``push_audio`` (thread-safe) and receives results through callbacks; nothing
here touches Qt, so the desktop app never blocks on the network.

Protocol reference: ``wss://api.x.ai/v1/stt`` with query-parameter config,
raw S16LE binary frames, ``{"type": "audio.done"}`` to finish, and
``transcript.created`` / ``transcript.partial`` / ``transcript.done`` events.
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import threading
import wave
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import numpy as np
from websockets.asyncio.client import connect
from websockets.exceptions import (
    ConnectionClosed,
    InvalidHandshake,
    InvalidStatus,
    InvalidURI,
)

from ai.grok_client import GrokClient
from core.exceptions import (
    AIError,
    AuthenticationError,
    RateLimitError,
    TranscriptionError,
    to_user_message,
)
from transcription.assembler import TranscriptAssembler
from transcription.audio_utils import boost_pcm16, pcm16_normalize
from transcription.models import LiveUpdate, TranscriptWord
from transcription.segmenting import segments_from_words

logger = logging.getLogger(__name__)

DEFAULT_STT_MODEL = "grok-voice-transcribe-2.0"
_FORMAT_LANGUAGES = {"ar", "de", "en", "es", "fr", "ja", "pt", "ru", "sv", "vi", "zh"}


@dataclass(slots=True)
class StreamingConfig:
    model: str = DEFAULT_STT_MODEL
    sample_rate: int = 16000
    language: str | None = None
    diarize: bool = True
    interim_results: bool = True
    endpointing_ms: int = 500
    smart_turn: float | None = 0.6
    smart_turn_timeout_ms: int | None = 3000
    format: bool = True
    filler_words: bool = False
    vad_threshold: float | None = None
    keyterms: tuple[str, ...] = field(default_factory=tuple)


def _clean_language(language: str | None) -> str | None:
    value = (language or "").strip().lower()
    if not value or value == "auto":
        return None
    return value


def build_stream_url(base_url: str, config: StreamingConfig) -> str:
    """Turn ``https://api.x.ai/v1`` into a fully configured ``wss://`` URL."""
    raw = (base_url or "").strip() or "https://api.x.ai/v1"
    parts = urlsplit(raw)
    scheme = {"http": "ws", "https": "wss"}.get(parts.scheme.lower(), parts.scheme.lower())
    if scheme not in {"ws", "wss"}:
        raise TranscriptionError("The API base URL must use http:// or https://.")
    path = parts.path.rstrip("/")
    if not path.endswith("/stt"):
        path = f"{path}/stt"

    params: list[tuple[str, str]] = [("model", config.model or DEFAULT_STT_MODEL)]
    if config.sample_rate:
        params.append(("sample_rate", str(int(config.sample_rate))))
    params.append(("encoding", "pcm"))
    if config.interim_results:
        params.append(("interim_results", "true"))
    if config.endpointing_ms is not None:
        params.append(("endpointing", str(int(config.endpointing_ms))))

    language = _clean_language(config.language)
    if language:
        params.append(("language", language))
        if config.format and language in _FORMAT_LANGUAGES:
            params.append(("format", "true"))
    if config.diarize:
        params.append(("diarize", "true"))
    if config.smart_turn is not None:
        params.append(("smart_turn", f"{max(0.0, min(1.0, config.smart_turn)):.2f}"))
        if config.smart_turn_timeout_ms:
            params.append(
                ("smart_turn_timeout", str(max(1, min(5000, int(config.smart_turn_timeout_ms)))))
            )
    if config.vad_threshold is not None:
        params.append(
            ("vad_threshold", f"{max(0.0, min(1.0, config.vad_threshold)):.2f}")
        )
    if config.filler_words:
        params.append(("filler_words", "true"))
    for term in config.keyterms[:100]:
        cleaned = str(term or "").strip()[:50]
        if cleaned:
            params.append(("keyterm", cleaned))

    query = urlencode(params, doseq=True)
    base_query = parts.query
    if base_query:
        existing = [(k, v) for k, v in parse_qsl(base_query) if k != "keyterm"]
        query = urlencode(existing + params, doseq=True)
    return urlunsplit((scheme, parts.netloc, path, query, ""))


class LiveSession:
    """One streaming STT connection driven from the AsyncRunner loop."""

    def __init__(
        self,
        client: GrokClient,
        config: StreamingConfig,
        loop: asyncio.AbstractEventLoop,
        on_update: Callable[[LiveUpdate], None],
        on_error: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
        source_rate: int = 16000,
        source_channels: int = 1,
        open_timeout: float = 15.0,
        final_timeout: float = 20.0,
    ) -> None:
        self._client = client
        self.config = config
        self._loop = loop
        self._on_update = on_update
        self._on_error = on_error
        self._on_close = on_close
        self._source_rate = max(1, int(source_rate))
        self._source_channels = max(1, int(source_channels))
        self._open_timeout = max(1.0, float(open_timeout))
        self._final_timeout = max(1.0, float(final_timeout))

        self._assembler = TranscriptAssembler()
        self._queue: asyncio.Queue[bytes | None] | None = None
        self._ws: Any = None
        self._pending: list[bytes] = []
        self._lock = threading.Lock()
        self._ready: asyncio.Event | None = None
        self._started = False
        self._stopping = False
        self._cancelled = False
        self._closed = False
        self._emitted_final = False
        self._future: Any = None

    # -- lifecycle ---------------------------------------------------------
    @property
    def is_active(self) -> bool:
        return self._started and not self._closed and not self._cancelled

    @property
    def emitted_count(self) -> int:
        return self._assembler.emitted_count

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._future = asyncio.run_coroutine_threadsafe(self._run(), self._loop)

    def push_audio(
        self,
        data: bytes,
        sample_rate: int | None = None,
        channels: int | None = None,
    ) -> None:
        if not data or self._stopping or self._cancelled:
            return
        try:
            pcm = pcm16_normalize(
                data,
                sample_rate or self._source_rate,
                channels or self._source_channels,
                self.config.sample_rate,
            )
        except Exception:  # noqa: BLE001 - never let capture crash the UI
            logger.exception("Could not normalize captured audio")
            return
        if not pcm:
            return
        with self._lock:
            if self._queue is None:
                if len(self._pending) < 400:
                    self._pending.append(pcm)
                return
            queue = self._queue
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._enqueue, queue, pcm)

    def stop(self) -> None:
        """Send ``audio.done`` and wait for the final transcript."""
        if self._stopping or self._cancelled or not self._started:
            return
        self._stopping = True
        self._post_stop()

    def cancel(self) -> None:
        """Abort without waiting for a final transcript."""
        if self._cancelled or self._closed:
            return
        self._cancelled = True
        self._stopping = True
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(self._abort)

    # -- internals ---------------------------------------------------------
    @staticmethod
    def _enqueue(queue: asyncio.Queue, pcm: bytes) -> None:
        queue.put_nowait(pcm)

    def _post_stop(self) -> None:
        with self._lock:
            queue = self._queue
        if queue is None:
            self._pending.clear()
            return
        with contextlib.suppress(RuntimeError):
            self._loop.call_soon_threadsafe(queue.put_nowait, None)

    def _abort(self) -> None:
        with self._lock:
            queue = self._queue
        if queue is not None:
            queue.put_nowait(None)
        if self._ws is not None:
            asyncio.ensure_future(self._ws.close())

    async def _run(self) -> None:
        assembler = self._assembler
        try:
            if self._cancelled:
                return
            headers = self._client.auth_headers()
            url = build_stream_url(self._client.base_url, self.config)
            logger.info(
                "Opening STT stream model=%s language=%s",
                self.config.model,
                _clean_language(self.config.language) or "auto",
            )
            async with connect(
                url,
                additional_headers=headers,
                open_timeout=self._open_timeout,
                close_timeout=5,
                ping_interval=20,
                ping_timeout=20,
                max_size=4 * 1024 * 1024,
            ) as ws:
                self._ws = ws
                self._ready = asyncio.Event()
                queue: asyncio.Queue[bytes | None] = asyncio.Queue()
                with self._lock:
                    self._queue = queue
                    buffered = self._pending
                    self._pending = []
                for chunk in buffered:
                    queue.put_nowait(chunk)
                if self._stopping:
                    queue.put_nowait(None)

                receiver = asyncio.create_task(self._receive(ws, queue))
                await self._wait_ready(receiver)
                await self._pump(ws, queue, receiver)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - boundary to callbacks
            if self._cancelled:
                logger.debug("STT session cancelled")
            else:
                logger.warning("STT session failed: %s", exc)
                self._emit_error(self._friendly_error(exc))
        finally:
            self._ws = None
            with self._lock:
                self._queue = None
            if not self._cancelled:
                self._flush_pending()
            self._close()

    def _friendly_error(self, exc: Exception) -> str:
        if isinstance(exc, InvalidStatus):
            status = getattr(getattr(exc, "response", None), "status_code", 0)
            if status in (401, 403):
                return "Grok rejected the API key. Check it in Settings or XAI_API_KEY."
            if status == 404:
                return "The streaming speech endpoint was not found. Check the API base URL."
            if status == 429:
                return "The speech service is rate limited. Wait a moment and retry."
            return f"The speech service rejected the connection ({status or 'unknown'})."
        if isinstance(
            exc, (AuthenticationError, RateLimitError, TranscriptionError, AIError)
        ):
            return to_user_message(exc)
        if isinstance(exc, (asyncio.TimeoutError, TimeoutError)):
            return "The speech service did not respond in time. Check your connection."
        if isinstance(exc, InvalidURI):
            return "The streaming speech URL is invalid. Check the API base URL in Settings."
        if isinstance(exc, InvalidHandshake):
            return "Could not open the streaming speech connection."
        if isinstance(exc, ConnectionClosed):
            code = getattr(exc.rcvd, "code", None) if exc.rcvd else None
            if code and code != 1000:
                return f"The speech service closed the connection (code {code})."
            return "The speech service closed the connection unexpectedly."
        return to_user_message(exc)

    async def _wait_ready(self, receiver: asyncio.Task) -> None:
        ready = self._ready
        if ready is None:
            raise TranscriptionError("The speech session was not initialized.")
        try:
            await asyncio.wait_for(ready.wait(), timeout=self._open_timeout)
        except asyncio.TimeoutError as exc:
            raise TranscriptionError(
                "The speech service did not start the session in time."
            ) from exc
        if receiver.done():
            await receiver

    async def _receive(self, ws, queue: asyncio.Queue) -> None:
        async for raw in ws:
            if isinstance(raw, bytes):
                continue
            try:
                event = json.loads(raw)
            except (ValueError, TypeError):
                logger.debug("Ignoring malformed STT frame: %s", str(raw)[:200])
                continue
            if not isinstance(event, dict):
                continue
            event_type = str(event.get("type") or "")
            if event_type == "transcript.created":
                if self._ready is not None:
                    self._ready.set()
                continue
            if event_type == "error":
                message = str(
                    event.get("message")
                    or (event.get("error") or {}).get("message")
                    or "The speech service reported an error."
                )
                raise TranscriptionError(message)
            update = self._assembler.feed(event)
            self._emit(update)
            if event_type == "transcript.done":
                return
        # Socket closed without ``transcript.done``; rely on the flush.

    async def _pump(self, ws, queue: asyncio.Queue, receiver: asyncio.Task) -> None:
        while True:
            getter: asyncio.Task = asyncio.create_task(queue.get())
            done, _ = await asyncio.wait(
                {getter, receiver}, return_when=asyncio.FIRST_COMPLETED
            )
            if getter not in done:
                getter.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await getter
                await receiver
                return
            item = getter.result()
            if item is None:
                break
            try:
                await ws.send(item)
            except ConnectionClosed:
                await receiver
                return
        try:
            await ws.send(json.dumps({"type": "audio.done"}))
        except ConnectionClosed:
            await receiver
            return
        try:
            await asyncio.wait_for(receiver, timeout=self._final_timeout)
        except asyncio.TimeoutError as exc:
            raise TranscriptionError(
                "The speech service did not return the final transcript in time."
            ) from exc

    def _flush_pending(self) -> None:
        update = self._assembler.flush()
        self._emit(update)

    def _emit(self, update: LiveUpdate) -> None:
        if update.segments:
            self._emitted_final = True
        if update.partial_text or update.segments or update.speech_final:
            self._safe_call(self._on_update, update)

    def _emit_error(self, message: str) -> None:
        if self._on_error is not None:
            self._safe_call(self._on_error, message)

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close is not None:
            self._safe_call(self._on_close)

    @staticmethod
    def _safe_call(callback: Callable, *args: Any) -> None:
        try:
            callback(*args)
        except Exception:  # noqa: BLE001 - a UI callback must never kill the session
            logger.exception("STT callback failed")


class BatchLiveSession:
    """Chunked live transcription for OpenAI-compatible speech endpoints.

    Groq and OpenAI expose batch ``/audio/transcriptions`` rather than xAI's
    realtime WebSocket. Captured PCM is buffered into short WAV chunks and
    transcribed sequentially, emitting finalized segments as each chunk returns.
    """

    def __init__(
        self,
        client: GrokClient,
        config: StreamingConfig,
        loop: asyncio.AbstractEventLoop,
        on_update: Callable[[LiveUpdate], None],
        on_error: Callable[[str], None] | None = None,
        on_close: Callable[[], None] | None = None,
        source_rate: int = 16000,
        source_channels: int = 1,
        chunk_seconds: float = 1.8,
        max_chunk_seconds: float = 6.0,
        silence_threshold: float = 80.0,
    ) -> None:
        self._client = client
        self.config = config
        self._loop = loop
        self._on_update = on_update
        self._on_error = on_error
        self._on_close = on_close
        self._source_rate = max(1, int(source_rate))
        self._source_channels = max(1, int(source_channels))
        self._chunk_seconds = max(1.0, float(chunk_seconds))
        self._max_chunk_seconds = max(self._chunk_seconds, float(max_chunk_seconds))
        self._silence_threshold = max(0.0, float(silence_threshold))

        self._buffer = bytearray()
        self._buffer_lock = threading.Lock()
        self._offset = 0.0
        self._started = False
        self._stopping = False
        self._cancelled = False
        self._closed = False
        self._emitted_count = 0
        self._chunks = 0
        self._last_transcript = ""
        self._future: Any = None

    @property
    def is_active(self) -> bool:
        return self._started and not self._closed and not self._cancelled

    @property
    def emitted_count(self) -> int:
        return self._emitted_count

    def start(self) -> None:
        if self._started:
            return
        self._started = True
        self._future = asyncio.run_coroutine_threadsafe(self._run(), self._loop)

    def push_audio(
        self,
        data: bytes,
        sample_rate: int | None = None,
        channels: int | None = None,
    ) -> None:
        if not data or self._stopping or self._cancelled:
            return
        try:
            pcm = pcm16_normalize(
                data,
                sample_rate or self._source_rate,
                channels or self._source_channels,
                self.config.sample_rate,
            )
        except Exception:  # noqa: BLE001 - never let capture crash the UI
            logger.exception("Could not normalize captured audio")
            return
        if not pcm:
            return
        with self._buffer_lock:
            self._buffer.extend(pcm)
            max_bytes = self.config.sample_rate * 2 * 120
            if len(self._buffer) > max_bytes:
                overflow = len(self._buffer) - max_bytes
                del self._buffer[:overflow]
                self._offset += overflow / 2.0 / self.config.sample_rate
                logger.warning("Live transcription buffer overflow; dropping old audio")

    def stop(self) -> None:
        if self._stopping or self._cancelled or not self._started:
            return
        self._stopping = True

    def cancel(self) -> None:
        if self._cancelled or self._closed:
            return
        self._cancelled = True
        self._stopping = True
        if self._future is not None:
            with contextlib.suppress(Exception):
                self._future.cancel()

    async def _run(self) -> None:
        try:
            while not self._stopping and not self._cancelled:
                await asyncio.sleep(0.12)
                if self._ready_to_flush():
                    await self._flush(final=False)
            if not self._cancelled:
                await self._flush(final=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - boundary to callbacks
            if not self._cancelled:
                logger.warning("Batch STT session failed: %s", exc)
                self._emit_error(to_user_message(exc))
        finally:
            self._close()

    def _buffered_seconds(self) -> float:
        with self._buffer_lock:
            size = len(self._buffer)
        return size / 2.0 / self.config.sample_rate

    def _ready_to_flush(self) -> bool:
        """Cut only after a pause so a question is not split mid-sentence.

        Fixed chunk sizes slice speech arbitrarily; waiting for a short quiet
        tail (bounded by ``max_chunk_seconds``) keeps interviewer questions
        whole for the transcriber and the question detector.
        """
        duration = self._buffered_seconds()
        if duration < self._chunk_seconds:
            return False
        if duration >= self._max_chunk_seconds:
            return True
        return self._trailing_silence()

    def _trailing_silence(self) -> bool:
        """True when the buffer ends on a pause rather than mid-speech.

        An absolute floor alone mistakes quiet interviewer audio (heard via
        speakers) for silence and slices a question apart. Comparing the tail
        with the loudest recent block keeps continuous soft speech whole while
        still cutting at genuine pauses and in noisy rooms.
        """
        window = int(self.config.sample_rate * 0.3) * 2
        context = int(self.config.sample_rate * 2.0) * 2
        with self._buffer_lock:
            size = min(len(self._buffer), context)
            data = bytes(self._buffer[-size:]) if size >= window else b""
        if len(data) < window:
            return False
        usable = len(data) - (len(data) % 2)
        samples = np.abs(np.frombuffer(data[:usable], dtype="<i2")).astype(np.float32)
        tail = float(samples[-(window // 2) :].mean())
        block = max(1, int(self.config.sample_rate * 0.25))
        blocks = samples[: (samples.size // block) * block].reshape(-1, block)
        speech_level = float(blocks.mean(axis=1).max()) if blocks.size else tail
        return tail < max(self._silence_threshold, speech_level * 0.35)

    def _take_chunk(self, final: bool) -> tuple[bytes, float, float] | None:
        with self._buffer_lock:
            size = len(self._buffer) - (len(self._buffer) % 2)
            if size <= 0:
                return None
            duration = size / 2.0 / self.config.sample_rate
            if not final and duration < self._chunk_seconds:
                return None
            if duration < 0.15:
                self._buffer.clear()
                return None
            data = bytes(self._buffer[:size])
            del self._buffer[:size]
            start = self._offset
            self._offset += duration
        return data, start, duration

    async def _flush(self, final: bool) -> None:
        chunk = self._take_chunk(final=final)
        if chunk is None:
            return
        data, start, duration = chunk
        # Amplify quiet far-field voices so Whisper and the voice gate both
        # handle softly spoken questions reliably.
        data = boost_pcm16(data)
        if not self._has_voice(data):
            return
        self._chunks += 1
        wav = self._wav_bytes(data)
        try:
            result = await self._client.stt_bytes(
                wav,
                filename=f"live-{self._chunks:04d}.wav",
                model=self.config.model,
                language=self.config.language,
                prompt=self._last_transcript[-400:] or None,
                timeout=90.0,
            )
        except AIError as exc:
            if "no speech" in str(exc).casefold():
                return
            raise
        text = (result.text or "").strip()
        if not text:
            return
        self._last_transcript = text
        words = self._offset_words(result.words, start)
        segments = segments_from_words(
            text,
            words,
            start=start,
            duration=max(duration, result.duration),
            multi_speaker=False,
        )
        if not segments:
            return
        self._emitted_count += len(segments)
        self._safe_call(
            self._on_update,
            LiveUpdate(
                partial_text="",
                segments=tuple(segments),
                speaker=segments[0].speaker,
                speech_final=True,
            ),
        )

    @staticmethod
    def _offset_words(
        raw: list[dict[str, Any]], offset: float
    ) -> list[TranscriptWord]:
        words: list[TranscriptWord] = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            try:
                start = float(item.get("start") or 0.0) + offset
                end = float(item.get("end") or 0.0) + offset
            except (TypeError, ValueError):
                continue
            words.append(
                TranscriptWord(text=text, start=start, end=max(start, end))
            )
        return words

    def _wav_bytes(self, pcm: bytes) -> bytes:
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(self.config.sample_rate)
            handle.writeframes(pcm)
        return buffer.getvalue()

    @staticmethod
    def _has_voice(pcm: bytes) -> bool:
        if len(pcm) < 2:
            return False
        samples = np.frombuffer(pcm[: len(pcm) - (len(pcm) % 2)], dtype="<i2")
        if samples.size == 0:
            return False
        return float(np.abs(samples).mean()) >= 60.0

    def _emit_error(self, message: str) -> None:
        if self._on_error is not None:
            self._safe_call(self._on_error, message)

    def _close(self) -> None:
        if self._closed:
            return
        self._closed = True
        if self._on_close is not None:
            self._safe_call(self._on_close)

    @staticmethod
    def _safe_call(callback: Callable, *args: Any) -> None:
        try:
            callback(*args)
        except Exception:  # noqa: BLE001 - a UI callback must never kill the session
            logger.exception("STT callback failed")
