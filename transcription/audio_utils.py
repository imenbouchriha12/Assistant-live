"""PCM helpers: downmix, resample and duration maths for streaming STT."""

from __future__ import annotations

import numpy as np

from core.exceptions import TranscriptionError

BYTES_PER_SAMPLE = 2  # signed 16-bit little-endian


def pcm16_frames(data: bytes, channels: int) -> int:
    if channels < 1:
        raise TranscriptionError("Invalid audio channel count.")
    usable = len(data) - (len(data) % (BYTES_PER_SAMPLE * channels))
    return usable // (BYTES_PER_SAMPLE * channels)


def pcm16_duration(data: bytes, sample_rate: int, channels: int = 1) -> float:
    if sample_rate <= 0:
        return 0.0
    return pcm16_frames(data, channels) / float(sample_rate)


def pcm16_to_mono(data: bytes, channels: int) -> np.ndarray:
    """Decode signed 16-bit PCM to float32 mono in [-1, 1]."""
    usable = len(data) - (len(data) % BYTES_PER_SAMPLE)
    if usable <= 0:
        return np.empty(0, dtype=np.float32)
    samples = np.frombuffer(data[:usable], dtype="<i2").astype(np.float32) / 32768.0
    if channels <= 1:
        return samples
    frames = samples.size // channels
    if frames == 0:
        return np.empty(0, dtype=np.float32)
    return samples[: frames * channels].reshape(frames, channels).mean(axis=1)


def resample_linear(samples: np.ndarray, source_rate: int, target_rate: int) -> np.ndarray:
    if samples.size == 0 or source_rate <= 0 or target_rate <= 0:
        return samples
    if source_rate == target_rate:
        return samples
    duration = samples.size / float(source_rate)
    target_size = max(1, int(round(duration * target_rate)))
    if target_size == 1:
        return samples[:1].copy()
    source_positions = np.arange(samples.size, dtype=np.float64)
    target_positions = np.linspace(0.0, samples.size - 1, target_size)
    return np.interp(target_positions, source_positions, samples)


def pcm16_normalize(
    data: bytes,
    sample_rate: int,
    channels: int,
    target_rate: int = 16000,
) -> bytes:
    """Convert captured PCM to mono signed 16-bit at ``target_rate``."""
    mono = pcm16_to_mono(data, max(1, channels))
    mono = resample_linear(mono, max(0, sample_rate), target_rate)
    if mono.size == 0:
        return b""
    return (np.clip(mono, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def boost_pcm16(
    data: bytes,
    target_rms: float = 0.10,
    max_gain: float = 8.0,
    floor_rms: float = 0.0012,
) -> bytes:
    """Lift very quiet speech toward a consistent level before STT.

    Interviewers heard through speakers are often several times quieter than
    the candidate's own voice. Whisper accuracy degrades sharply on such low
    levels, so softly voiced chunks are amplified with a bounded gain. Silence
    and noise-only chunks stay untouched so background hiss is not turned into
    fake speech.
    """
    usable = len(data) - (len(data) % BYTES_PER_SAMPLE)
    if usable <= 0:
        return data
    samples = np.frombuffer(data[:usable], dtype="<i2").astype(np.float32)
    rms = float(np.sqrt(np.mean(np.square(samples / 32768.0))))
    if rms <= floor_rms or rms >= target_rms:
        return data
    gain = min(max(max_gain, 1.0), target_rms / rms)
    if gain <= 1.1:
        return data
    boosted = np.clip(samples * gain, -32768.0, 32767.0).astype("<i2")
    return boosted.tobytes()


def seconds_to_ms(seconds: float) -> int:
    return int(round(max(0.0, seconds) * 1000.0))
