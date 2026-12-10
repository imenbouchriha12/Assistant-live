"""Sentence-aware text chunking with overlap."""

from __future__ import annotations

import re

_WHITESPACE = re.compile(r"[ \t\u00a0]+")
_PARAGRAPH_SPLIT = re.compile(r"\n\s*\n+")
_SENTENCE_SPLIT = re.compile(r"(?<=[.!?؟。;؛])\s+")


def normalize_text(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = _WHITESPACE.sub(" ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _units(text: str) -> list[str]:
    blocks: list[str] = []
    for paragraph in _PARAGRAPH_SPLIT.split(text):
        paragraph = paragraph.strip()
        if not paragraph:
            continue
        # Treat soft line breaks (common in PDF extraction) as spaces.
        paragraph = paragraph.replace("\n", " ")
        for sentence in _SENTENCE_SPLIT.split(paragraph):
            sentence = sentence.strip()
            if sentence:
                blocks.append(sentence)
    return blocks


def chunk_text(text: str, size: int = 900, overlap: int = 150) -> list[str]:
    size = max(200, int(size))
    overlap = max(0, min(int(overlap), size // 2))
    cleaned = normalize_text(text)
    if not cleaned:
        return []
    if len(cleaned) <= size:
        return [cleaned]

    chunks: list[str] = []
    current = ""
    for unit in _units(cleaned):
        while len(unit) > size:
            if current:
                chunks.append(current)
                current = ""
            chunks.append(unit[:size])
            unit = unit[size:]
        if not unit:
            continue
        if not current:
            current = unit
        elif len(current) + 1 + len(unit) <= size:
            current = f"{current} {unit}"
        else:
            chunks.append(current)
            tail = current[-overlap:] if overlap else ""
            if tail and " " in tail:
                tail = tail.split(" ", 1)[1]
            current = f"{tail} {unit}".strip() if tail else unit
    if current.strip():
        chunks.append(current.strip())
    return [c for c in chunks if c.strip()]
