"""Sentence splitting and speaker-turn segmentation."""

from __future__ import annotations

import re

from transcription.models import TranscriptSegment, TranscriptWord

_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?…؟])\s+", re.UNICODE)
_WHITESPACE = re.compile(r"\s+", re.UNICODE)


def clean_text(text: str) -> str:
    return _WHITESPACE.sub(" ", (text or "").strip())


def split_sentences(text: str) -> list[str]:
    """Split on sentence punctuation. Keeps the punctuation and order."""
    cleaned = clean_text(text)
    if not cleaned:
        return []
    parts = [part.strip() for part in _SENTENCE_BOUNDARY.split(cleaned)]
    return [part for part in parts if part]


def _word_text(words: list[TranscriptWord]) -> str:
    return clean_text(" ".join(word.text for word in words if word.text.strip()))


def _speaker_of(words: list[TranscriptWord]) -> int | None:
    for word in words:
        if word.speaker is not None:
            return word.speaker
    return None


def _single_segment(
    text: str,
    words: list[TranscriptWord],
    start: float,
    end: float,
) -> list[TranscriptSegment]:
    content = clean_text(text) or _word_text(words)
    if not content:
        return []
    seg_start = start
    seg_end = end
    if words:
        seg_start = min(seg_start, words[0].start) if seg_start else words[0].start
        seg_end = max(seg_end, max(word.end for word in words))
    if seg_end <= seg_start:
        seg_end = seg_start + 0.01
    return [
        TranscriptSegment(
            text=content,
            start=round(seg_start, 3),
            end=round(seg_end, 3),
            speaker=_speaker_of(words),
            sentences=tuple(split_sentences(content)),
        )
    ]


def segments_from_words(
    text: str,
    words: list[TranscriptWord],
    start: float = 0.0,
    duration: float = 0.0,
    multi_speaker: bool = True,
) -> list[TranscriptSegment]:
    """Build segments from word timings, splitting when speakers change."""
    end = start + duration if duration > 0 else 0.0
    if not words:
        return _single_segment(text, [], start, end)

    speakers = {word.speaker for word in words if word.speaker is not None}
    if not multi_speaker or len(speakers) <= 1:
        return _single_segment(text, words, start, end)

    turns: list[dict] = []
    for word in words:
        if not word.text.strip():
            continue
        if turns and turns[-1]["speaker"] == word.speaker:
            turns[-1]["words"].append(word)
            turns[-1]["end"] = max(turns[-1]["end"], word.end)
        else:
            turns.append(
                {"speaker": word.speaker, "start": word.start, "end": word.end, "words": [word]}
            )

    segments: list[TranscriptSegment] = []
    for turn in turns:
        content = _word_text(turn["words"])
        if not content:
            continue
        segments.append(
            TranscriptSegment(
                text=content,
                start=round(turn["start"], 3),
                end=round(max(turn["end"], turn["start"]) + 0.001, 3),
                speaker=turn["speaker"],
                sentences=tuple(split_sentences(content)),
            )
        )
    return segments or _single_segment(text, words, start, end)
