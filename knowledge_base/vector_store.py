"""ChromaDB persistent vector store wrapper."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from core.exceptions import KnowledgeBaseError

logger = logging.getLogger(__name__)

COLLECTION_NAME = "interview_knowledge"


class VectorStore:
    def __init__(self, persist_dir: Path) -> None:
        try:
            import chromadb
            from chromadb.config import Settings
        except ImportError as exc:  # pragma: no cover
            raise KnowledgeBaseError("Vector database is unavailable (chromadb missing).") from exc

        self._dir = Path(persist_dir)
        self._dir.mkdir(parents=True, exist_ok=True)
        try:
            self._client = chromadb.PersistentClient(
                path=str(self._dir),
                settings=Settings(anonymized_telemetry=False, allow_reset=True),
            )
            self._collection = self._client.get_or_create_collection(
                name=COLLECTION_NAME,
                metadata={"hnsw:space": "cosine"},
                embedding_function=None,
            )
        except Exception as exc:  # noqa: BLE001 - chroma raises varied errors
            raise KnowledgeBaseError(f"Could not open the knowledge index: {exc}") from exc

    def add(
        self,
        entry_id: str,
        chunks: list[str],
        embeddings: list[list[float]],
        metadata: dict[str, Any] | None = None,
    ) -> None:
        if not chunks:
            return
        if len(chunks) != len(embeddings):
            raise KnowledgeBaseError("Chunk/embedding count mismatch.")
        ids = [f"{entry_id}:{index}" for index in range(len(chunks))]
        base = {str(key): value for key, value in (metadata or {}).items() if value is not None}
        base["entry_id"] = entry_id
        metadatas = []
        for index in range(len(chunks)):
            item = dict(base)
            item["chunk"] = index
            metadatas.append(item)
        try:
            self._collection.add(
                ids=ids,
                documents=chunks,
                embeddings=embeddings,
                metadatas=metadatas,
            )
        except Exception as exc:  # noqa: BLE001
            raise KnowledgeBaseError(f"Could not index knowledge entry: {exc}") from exc

    def query(
        self,
        embedding: list[float],
        limit: int = 4,
        where: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        try:
            if self._collection.count() == 0:
                return []
            kwargs: dict[str, Any] = {
                "query_embeddings": [embedding],
                "n_results": max(1, int(limit)),
                "include": ["documents", "metadatas", "distances"],
            }
            if where:
                kwargs["where"] = where
            result = self._collection.query(**kwargs)
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vector query failed: %s", exc)
            return []

        documents = (result.get("documents") or [[]])[0]
        metadatas = (result.get("metadatas") or [[]])[0]
        distances = (result.get("distances") or [[]])[0]
        hits: list[dict[str, Any]] = []
        for text, meta, distance in zip(documents, metadatas, distances):
            meta = meta or {}
            entry_id = str(meta.get("entry_id") or "")
            document_id = str(meta.get("document_id") or entry_id)
            filename = str(meta.get("filename") or meta.get("source_name") or "")
            hits.append(
                {
                    "text": text or "",
                    "document_id": document_id,
                    "filename": filename,
                    "score": 1.0 - float(distance or 0.0),
                    "entry_id": entry_id,
                    "title": str(meta.get("title") or ""),
                    "category": str(meta.get("category") or ""),
                    "source_type": str(meta.get("source_type") or ""),
                    "source_name": str(meta.get("source_name") or filename),
                    "source_url": str(meta.get("source_url") or ""),
                    "kind": str(meta.get("kind") or "fact"),
                }
            )
        return hits

    def delete_entry(self, entry_id: str) -> None:
        try:
            self._collection.delete(where={"entry_id": entry_id})
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vector delete failed for entry %s: %s", entry_id, exc)

    def delete_document(self, document_id: str) -> None:
        try:
            self._collection.delete(where={"document_id": document_id})
        except Exception as exc:  # noqa: BLE001
            logger.warning("Vector delete failed for %s: %s", document_id, exc)

    def count(self) -> int:
        try:
            return int(self._collection.count())
        except Exception:  # noqa: BLE001
            return 0
