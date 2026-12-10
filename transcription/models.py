"""Value objects shared by the transcription service and its callers."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True, frozen=True)
class TranscriptWord:
    text: str
    start: float = 0.0
    end: float = 0.0
    speaker: int | None = None


@dataclass(slots=True, frozen=True)
class TranscriptSegment:
    """A finalized utterance (or speaker turn) with audio timestamps."""

    text: str
    start: float = 0.0
    end: float = 0.0
    speaker: int | None = None
    sentences: tuple[str, ...] = ()
    is_final: bool = True

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


@dataclass(slots=True, frozen=True)
class LiveUpdate:
    """State emitted while a live session runs.

    ``partial_text`` is the in-progress utterance for display only. ``segments``
    contains utterances that are safe to store; each one is emitted once.
    """

    partial_text: str = ""
    segments: tuple[TranscriptSegment, ...] = ()
    speaker: int | None = None
    speech_final: bool = False


@dataclass(slots=True)
class TranscriptionResult:
    text: str = ""
    language: str = ""
    duration: float = 0.0
    words: list[TranscriptWord] = field(default_factory=list)
    segments: list[TranscriptSegment] = field(default_factory=list)
