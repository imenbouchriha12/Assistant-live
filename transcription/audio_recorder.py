"""Microphone capture to 16-bit PCM WAV with a live level meter."""

from __future__ import annotations

import logging
import sys
import time
import uuid
import wave
from pathlib import Path

from PySide6.QtCore import QObject, Signal

from config import paths
from core.exceptions import TranscriptionError
from transcription.loopback import LOOPBACK_DEVICE, SystemLoopbackCapture

logger = logging.getLogger(__name__)

try:  # QtMultimedia ships with PySide6, but stay defensive for headless setups
    from PySide6.QtMultimedia import QAudioFormat, QAudioSource, QMediaDevices
    _MULTIMEDIA_AVAILABLE = True
except ImportError:  # pragma: no cover
    _MULTIMEDIA_AVAILABLE = False
    QAudioFormat = QAudioSource = QMediaDevices = None  # type: ignore[assignment]


class AudioRecorder(QObject):
    level_changed = Signal(float)  # 0.0 .. 1.0
    audio_frame = Signal(bytes)  # raw interleaved S16LE for live STT
    recording_changed = Signal(bool)
    error = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._source: "QAudioSource | None" = None
        self._loopback: SystemLoopbackCapture | None = None
        self._io = None
        self._buffer = bytearray()
        self._format = None
        self._sample_format = None
        self._wav_path: Path | None = None
        self._channels = 1
        self._sample_rate = 16000
        self._sample_width = 2

    # -- devices -----------------------------------------------------------
    @staticmethod
    def device_names() -> list[str]:
        if not _MULTIMEDIA_AVAILABLE:
            return []
        try:
            return [device.description() for device in QMediaDevices.audioInputs()]
        except Exception:  # pragma: no cover - platform audio plugin issues
            return []

    @staticmethod
    def is_available() -> bool:
        return bool(AudioRecorder.device_names())

    def _find_device(self, name: str):
        devices = QMediaDevices.audioInputs()
        if not devices:
            raise TranscriptionError("No microphone was found on this device.")
        if name:
            for device in devices:
                if device.description() == name:
                    return device
        return QMediaDevices.defaultAudioInput() or devices[0]

    def _pick_format(self, device) -> "QAudioFormat":
        preferred = device.preferredFormat()
        if self._is_usable(preferred) and device.isFormatSupported(preferred):
            return preferred

        sample_formats = (
            QAudioFormat.Int16,
            QAudioFormat.Float,
            QAudioFormat.Int32,
            QAudioFormat.UInt8,
        )
        candidates = ((16000, 1), (44100, 1), (48000, 1), (48000, 2), (44100, 2))
        for rate, channels in candidates:
            for sample_format in sample_formats:
                fmt = QAudioFormat()
                fmt.setSampleRate(rate)
                fmt.setChannelCount(channels)
                fmt.setSampleFormat(sample_format)
                if device.isFormatSupported(fmt):
                    return fmt
        description = device.description() or "This microphone"
        raise TranscriptionError(
            f"{description} does not expose a PCM capture format usable for "
            "transcription. Pick another input device in Settings."
        )

    @staticmethod
    def _is_usable(fmt: "QAudioFormat | None") -> bool:
        if fmt is None or not fmt.isValid():
            return False
        if fmt.sampleRate() < 8000 or not 1 <= fmt.channelCount() <= 2:
            return False
        return fmt.sampleFormat() in (
            QAudioFormat.Int16,
            QAudioFormat.Float,
            QAudioFormat.Int32,
            QAudioFormat.UInt8,
        )

    @property
    def is_recording(self) -> bool:
        return self._source is not None or self._loopback is not None

    @property
    def sample_rate(self) -> int:
        return self._sample_rate

    @property
    def channels(self) -> int:
        return self._channels

    # -- lifecycle ---------------------------------------------------------
    def start(self, device_name: str = "") -> Path:
        if self.is_recording:
            raise TranscriptionError("A recording is already in progress.")
        if device_name == LOOPBACK_DEVICE:
            return self._start_loopback()
        if not _MULTIMEDIA_AVAILABLE:
            raise TranscriptionError("Audio capture is unavailable in this environment.")

        device = self._find_device(device_name)
        fmt = self._pick_format(device)
        try:
            self._source = QAudioSource(device, fmt, self)
        except Exception as exc:  # noqa: BLE001
            self._source = None
            raise TranscriptionError(f"Could not open the microphone: {exc}") from exc

        self._format = fmt
        self._sample_format = fmt.sampleFormat()
        self._channels = fmt.channelCount()
        self._sample_rate = fmt.sampleRate()
        self._sample_width = 2
        self._buffer = bytearray()
        self._wav_path = paths.recordings_dir() / (
            f"rec_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
        )

        self._io = self._source.start()
        if self._io is None:
            self._source = None
            raise TranscriptionError("Could not start audio capture.")
        self._io.readyRead.connect(self._on_ready_read)
        self.recording_changed.emit(True)
        logger.info("Recording started (%s Hz, %s ch)", self._sample_rate, self._channels)
        return self._wav_path

    def _start_loopback(self) -> Path:
        self._channels = 1
        self._sample_rate = 16000
        self._sample_width = 2
        self._sample_format = None
        self._buffer = bytearray()
        self._wav_path = paths.recordings_dir() / (
            f"rec_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
        )

        capture = SystemLoopbackCapture(self)
        capture.audio_frame.connect(self._on_loopback_frame)
        capture.failed.connect(self._on_loopback_failed)
        self._loopback = capture
        if not capture.start():
            self._loopback = None
            capture.deleteLater()
            raise TranscriptionError(
                capture.last_error or "Could not capture the system output."
            )
        self.recording_changed.emit(True)
        logger.info("Recording started (system loopback)")
        return self._wav_path

    def _on_loopback_frame(self, data: bytes) -> None:
        if not data:
            return
        self._buffer.extend(data)
        self.level_changed.emit(self._level(data))
        self.audio_frame.emit(data)

    def _on_loopback_failed(self, message: str) -> None:
        logger.warning("System loopback capture failed: %s", message)
        self.error.emit(message)

    def stop(self) -> Path | None:
        if self._loopback is not None:
            capture, self._loopback = self._loopback, None
            capture.stop()
            capture.deleteLater()
            self.recording_changed.emit(False)
            return self._finish_recording()
        if not self._source:
            return None
        try:
            remaining = self._io.readAll() if self._io else b""
            if remaining:
                tail = self._to_pcm16(bytes(remaining))
                if tail:
                    self._buffer.extend(tail)
                    self.audio_frame.emit(tail)
        except Exception:  # noqa: BLE001 - device may vanish mid-call
            pass
        try:
            self._source.stop()
        finally:
            self._source = None
            self._io = None
            self.recording_changed.emit(False)
        return self._finish_recording()

    def _finish_recording(self) -> Path | None:
        path = self._wav_path
        self._wav_path = None
        if not path or not self._buffer:
            logger.warning("Recording stopped with no audio captured")
            self._buffer.clear()
            return None
        try:
            self._write_wav(path, bytes(self._buffer))
        except OSError as exc:
            raise TranscriptionError(f"Could not save the recording: {exc}") from exc
        finally:
            self._buffer.clear()
        logger.info("Recording saved (%d KB)", path.stat().st_size // 1024)
        return path

    def cancel(self) -> None:
        if self._loopback is not None:
            capture, self._loopback = self._loopback, None
            capture.stop()
            capture.deleteLater()
        if self._source:
            try:
                self._source.stop()
            finally:
                self._source = None
                self._io = None
        self._buffer.clear()
        self._wav_path = None
        self.recording_changed.emit(False)

    # -- internals ---------------------------------------------------------
    def _on_ready_read(self) -> None:
        if not self._io:
            return
        data = self._to_pcm16(bytes(self._io.readAll()))
        if not data:
            return
        self._buffer.extend(data)
        self.level_changed.emit(self._level(data))
        self.audio_frame.emit(data)

    def _to_pcm16(self, data: bytes) -> bytes:
        """Convert the device sample format to interleaved S16LE."""
        if not data or self._sample_format in (None, QAudioFormat.Int16):
            return data
        import numpy as np

        native = "<" if sys.byteorder == "little" else ">"
        try:
            if self._sample_format == QAudioFormat.Float:
                usable = len(data) - (len(data) % 4)
                samples = np.frombuffer(data[:usable], dtype=f"{native}f4")
                return (np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
            if self._sample_format == QAudioFormat.Int32:
                usable = len(data) - (len(data) % 4)
                samples = np.frombuffer(data[:usable], dtype=f"{native}i4")
                return (samples >> 16).astype("<i2").tobytes()
            if self._sample_format == QAudioFormat.UInt8:
                samples = np.frombuffer(data, dtype=np.uint8).astype(np.int16)
                return ((samples - 128) << 8).astype("<i2").tobytes()
        except (ValueError, TypeError):
            logger.warning("Could not convert captured audio to PCM16", exc_info=True)
        return b""

    def _level(self, data: bytes) -> float:
        try:
            import numpy as np

            samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
            if samples.size == 0:
                return 0.0
            rms = float(np.sqrt(np.mean(np.square(samples))))
            return max(0.0, min(1.0, rms * 6.0))
        except (ValueError, TypeError):
            return 0.0

    def _write_wav(self, path: Path, pcm: bytes) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as wav:
            wav.setnchannels(self._channels)
            wav.setsampwidth(self._sample_width)
            wav.setframerate(self._sample_rate)
            wav.writeframes(pcm)
