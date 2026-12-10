"""Stateful reducer for xAI ``transcript.*`` WebSocket events.

The server reports *chunk* text. Interim chunks may change, chunk finals lock,
and ``speech_final`` marks the end of an utterance. This assembler stitches
chunks into utterances, splits speaker turns and guarantees that a finalized
sentence is emitted only once.
"""

from __future__ import annotations

import re
from typing import Any

from transcription.models import LiveUpdate, TranscriptSegment, TranscriptWord
from transcription.segmenting import clean_text, segments_from_words

_EDGE_PUNCT = re.compile(r"^[^\w\u0600-\u06FF]+|[^\w\u0600-\u06FF]+$", re.UNICODE)
_WHITESPACE = re.compile(r"\s+", re.UNICODE)


def _norm(text: str) -> str:
    return _WHITESPACE.sub(" ", _EDGE_PUNCT.sub("", (text or "").casefold())).strip()


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


class TranscriptAssembler:
    def __init__(self) -> None:
        self._locked: list[tuple[float, str]] = []
        self._interim: tuple[float, str] | None = None
        self._words: dict[tuple, TranscriptWord] = {}
        self._seen: set[str] = set()
        self._emitted_count = 0
        self._utterance_start: float | None = None
        self._last_speaker: int | None = None

    # -- public ------------------------------------------------------------
    @property
    def emitted_count(self) -> int:
        return self._emitted_count

    def reset(self) -> None:
        self._locked.clear()
        self._interim = None
        self._words.clear()
        self._seen.clear()
        self._emitted_count = 0
        self._utterance_start = None
        self._last_speaker = None

    def feed(self, event: dict[str, Any]) -> LiveUpdate:
        event_type = str(event.get("type") or "")
        if event_type == "transcript.created":
            return LiveUpdate()
        if event_type == "transcript.done":
            update = self.flush()
            fallback = self._done_fallback(event)
            if fallback is not None:
                update = LiveUpdate(segments=update.segments + (fallback,))
            return update
        if event_type != "transcript.partial":
            return LiveUpdate()

        text = clean_text(str(event.get("text") or ""))
        start = _as_float(event.get("start"), 0.0)
        duration = max(0.0, _as_float(event.get("duration"), 0.0))
        is_final = bool(event.get("is_final"))
        speech_final = bool(event.get("speech_final"))
        words = self._remember_words(event.get("words"))
        if words:
            self._last_speaker = words[-1].speaker
        if self._utterance_start is None and (text or words):
            self._utterance_start = start

        if not is_final:
            self._interim = (start, text) if text else None
            return LiveUpdate(
                partial_text=self._compose_interim(),
                speaker=self._last_speaker,
            )

        if text:
            self._add_locked(start, text)
        self._interim = None

        if not speech_final:
            return LiveUpdate(
                partial_text=self._compose_locked(),
                speaker=self._last_speaker,
            )

        segments = self._finalize(start, duration)
        return LiveUpdate(
            partial_text="",
            segments=segments,
            speaker=self._last_speaker,
            speech_final=True,
        )

    def flush(self) -> LiveUpdate:
        if not self._locked and self._interim is None:
            return LiveUpdate()
        if self._interim is not None:
            start, text = self._interim
            if text:
                self._add_locked(start, text)
            self._interim = None
        segments = self._finalize(0.0, 0.0)
        return LiveUpdate(segments=segments, speech_final=True)

    # -- internals ---------------------------------------------------------
    def _remember_words(self, raw: Any) -> list[TranscriptWord]:
        parsed: list[TranscriptWord] = []
        if not isinstance(raw, list):
            return parsed
        for item in raw:
            if not isinstance(item, dict):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            start = round(_as_float(item.get("start"), 0.0), 3)
            end = round(_as_float(item.get("end"), start), 3)
            speaker = item.get("speaker")
            speaker = int(speaker) if isinstance(speaker, int) else None
            word = TranscriptWord(text=text, start=start, end=max(start, end), speaker=speaker)
            key = (word.text, word.start, word.end, word.speaker)
            self._words[key] = word
            parsed.append(word)
        return parsed

    def _ordered_words(self) -> list[TranscriptWord]:
        return sorted(self._words.values(), key=lambda word: (word.start, word.end))

    def _add_locked(self, start: float, text: str) -> None:
        previous = self._compose_locked()
        if previous and _norm(text).startswith(_norm(previous)):
            # The event already contains the whole utterance so far.
            self._locked = [(start, text)]
            return
        self._locked = [
            (chunk_start, chunk_text)
            for chunk_start, chunk_text in self._locked
            if abs(chunk_start - start) > 0.05
        ]
        self._locked.append((start, text))
        self._locked.sort(key=lambda item: item[0])

    def _compose_locked(self) -> str:
        return clean_text(" ".join(text for _, text in self._locked))

    def _compose_interim(self) -> str:
        locked = self._compose_locked()
        interim = clean_text(self._interim[1]) if self._interim else ""
        if not interim:
            return locked
        if locked and _norm(interim).startswith(_norm(locked)):
            return interim
        return clean_text(f"{locked} {interim}")

    def _finalize(self, start: float, duration: float) -> tuple[TranscriptSegment, ...]:
        text = self._compose_locked()
        words = self._ordered_words()
        if not text and not words:
            self._reset_utterance()
            return ()

        utterance_start = self._utterance_start
        if utterance_start is None:
            utterance_start = start or (words[0].start if words else 0.0)
        utterance_end = start + duration if duration > 0 else 0.0
        if words:
            utterance_end = max(utterance_end, max(word.end for word in words))

        candidates = segments_from_words(
            text,
            words,
            start=utterance_start,
            duration=max(0.0, utterance_end - utterance_start),
            multi_speaker=True,
        )
        emitted: list[TranscriptSegment] = []
        for segment in candidates:
            key = _norm(segment.text)
            if not key or key in self._seen:
                continue
            self._seen.add(key)
            emitted.append(segment)
        self._emitted_count += len(emitted)
        self._reset_utterance()
        return tuple(emitted)

    def _reset_utterance(self) -> None:
        self._locked.clear()
        self._interim = None
        self._words.clear()
        self._utterance_start = None

    def _done_fallback(self, event: dict[str, Any]) -> TranscriptSegment | None:
        """Use ``transcript.done`` only when no utterance was ever emitted."""
        if self._emitted_count:
            return None
        text = clean_text(str(event.get("text") or ""))
        key = _norm(text)
        if not key or key in self._seen:
            return None
        self._seen.add(key)
        self._emitted_count += 1
        duration = max(0.0, _as_float(event.get("duration"), 0.0))
        segments = segments_from_words(text, [], 0.0, duration)
        return segments[0] if segments else None
