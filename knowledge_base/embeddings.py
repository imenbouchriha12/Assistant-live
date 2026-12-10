"""Deterministic local embeddings (no model downloads required).

Feature-hashing of word unigrams and bigrams into a fixed vector space gives
solid lexical-semantic retrieval for CV/job-description matching while keeping
the app fully offline for indexing.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections import Counter

import numpy as np

_TOKEN_RE = re.compile(r"\w+", re.UNICODE)


class HashingEmbedder:
    def __init__(self, dimensions: int = 768) -> None:
        self.dimensions = max(64, int(dimensions))

    def _grams(self, text: str) -> list[str]:
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return []
        grams = list(tokens)
        grams.extend(f"{a}_{b}" for a, b in zip(tokens, tokens[1:]))
        return grams

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        vector = np.zeros(self.dimensions, dtype=np.float32)
        counts = Counter(self._grams(text))
        for gram, count in counts.items():
            digest = hashlib.blake2b(
                gram.encode("utf-8"), digest_size=8, person=b"ic-embed"
            ).digest()
            value = int.from_bytes(digest, "little")
            index = value % self.dimensions
            sign = -1.0 if (value >> 63) & 1 else 1.0
            vector[index] += sign * (1.0 + math.log(count))
        norm = float(np.linalg.norm(vector))
        if norm > 0:
            vector /= norm
        return vector.tolist()

    def embed_one(self, text: str) -> list[float]:
        return self._embed_one(text)
