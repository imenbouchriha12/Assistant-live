from __future__ import annotations

import wave

import numpy as np
import pytest
from PySide6.QtCore import QObject, Signal

import httpx
from services.container import ServiceContainer
from transcription import audio_recorder as recorder_module
from transcription.audio_recorder import AudioRecorder
from transcription.loopback import LOOPBACK_DEVICE, convert_to_pcm16, is_available
from ui.widgets.transcript_panel import TranscriptPanel


def test_convert_float_stereo_48k_to_mono_pcm16_16k():
    tone = 0.5 * np.sin(2 * np.pi * 440 * np.arange(48000) / 48000.0)
    stereo = np.repeat(tone.astype(np.float32)[:, None], 2, axis=1)

    converted = convert_to_pcm16(stereo.tobytes(), 48000, 2, True, 32)
    samples = np.frombuffer(converted, dtype="<i2").astype(np.float32) / 32768.0

    assert 15990 <= samples.size <= 16010
    assert float(np.sqrt(np.mean(samples**2))) > 0.25


def test_convert_pcm16_is_downmixed_and_resampled():
    samples = np.zeros((48000, 2), dtype="<i2")
    samples[:, 0] = 16000
    samples[:, 1] = 8000

    converted = convert_to_pcm16(samples.tobytes(), 48000, 2, False, 16)
    mono = np.frombuffer(converted, dtype="<i2")

    assert 15990 <= mono.size <= 16010
    assert 11500 <= int(mono[mono.size // 2]) <= 12500


def test_convert_silence_stays_silent():
    silence = np.zeros((48000, 2), dtype=np.float32).tobytes()
    converted = convert_to_pcm16(silence, 48000, 2, True, 32)
    assert converted
    assert not np.frombuffer(converted, dtype="<i2").any()


def test_convert_rejects_unusual_sample_depths():
    assert convert_to_pcm16(b"\x00" * 300, 48000, 2, False, 24) == b""
    assert convert_to_pcm16(b"", 48000, 2, True, 32) == b""


class _FakeCapture(QObject):
    audio_frame = Signal(bytes)
    failed = Signal(str)
    instances: list["_FakeCapture"] = []

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.started = False
        self.stopped = False
        self.last_error = ""
        _FakeCapture.instances.append(self)

    def start(self) -> bool:
        self.started = True
        return True

    def stop(self) -> None:
        self.stopped = True


def test_recorder_loopback_writes_a_16k_mono_wav(qapp, tmp_path, monkeypatch):
    monkeypatch.setenv("INTERVIEW_COPILOT_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(recorder_module, "SystemLoopbackCapture", _FakeCapture)
    recorder = AudioRecorder()

    path = recorder.start(LOOPBACK_DEVICE)
    capture = _FakeCapture.instances[-1]
    assert capture.started
    assert recorder.is_recording
    assert recorder.sample_rate == 16000
    assert recorder.channels == 1

    frame = np.zeros(1600, dtype="<i2").tobytes()
    capture.audio_frame.emit(frame)
    saved = recorder.stop()

    assert capture.stopped
    assert not recorder.is_recording
    assert saved == path and saved.exists()
    with wave.open(str(saved), "rb") as wav:
        assert wav.getframerate() == 16000
        assert wav.getnchannels() == 1
        assert wav.getnframes() == 1600


def test_transcript_panel_exposes_the_loopback_device(qapp, tmp_path):
    container = ServiceContainer(
        settings_path=tmp_path / "settings.json",
        secrets_path=tmp_path / "secrets.json",
        db_path=tmp_path / "app.db",
        kb_dir=tmp_path / "chroma",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    try:
        panel = TranscriptPanel(container.i18n)
        panel.set_devices(["Mic A"], "", loopback_label="Sortie système")
        index = panel.device_combo.findData(LOOPBACK_DEVICE)
        assert index >= 0
        panel.device_combo.setCurrentIndex(index)
        assert panel.selected_device() == LOOPBACK_DEVICE

        panel.set_devices([], "", loopback_label="Sortie système")
        assert panel.record_button.isEnabled()
    finally:
        container.shutdown()


@pytest.mark.skipif(not is_available(), reason="Windows only")
def test_loopback_is_available_on_windows():
    assert is_available()
