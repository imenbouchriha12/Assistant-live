"""Personal knowledge base: ingestion, editing, semantic search and retrieval."""

from __future__ import annotations

import logging
import re
from pathlib import Path
from typing import Callable, Iterable

from config import paths
from config.constants import (
    KNOWLEDGE_CATEGORIES,
    QA_DIFFICULTIES,
    QUESTION_CATEGORIES,
    SUPPORTED_LANGUAGES,
)
from config.settings import SettingsManager
from core.exceptions import DuplicateQuestionError, KnowledgeBaseError, ValidationError
from database.repositories import (
    DocumentRepository,
    KnowledgeEntryRepository,
    clean_questions,
    clean_tags,
)
from knowledge_base.chunker import chunk_text
from knowledge_base.embeddings import HashingEmbedder
from knowledge_base.extractor import (
    ExtractedEntry,
    extract_entries,
    guess_category,
)
from knowledge_base.parsers import SUPPORTED_EXTENSIONS, parse_document, supported_file
from knowledge_base.url_importer import UrlContent, fetch_url, normalize_url
from models.entities import (
    Document,
    KnowledgeEntry,
    KnowledgeHit,
    RetrievedChunk,
    normalize_question,
)
from models.enums import DocumentStatus

logger = logging.getLogger(__name__)

_URL_DEFAULT_CATEGORY = {
    "github_profile": "personal_introduction",
    "github_repo": "professional_projects",
    "portfolio_url": "professional_projects",
}
_DUPLICATE_SCORE = 0.65
_DUPLICATE_OVERLAP = 0.5
_QUESTION_STOPWORDS = frozenset(
    "a an the and or but that this i me my we our you your he she it they them their "
    "us to of in on at for from with about as is are was were be been being do does "
    "did have has had can could would should will shall may might must not no yes so "
    "such very just also please".split()
)
# Hashing embeddings give near-zero cosine similarity to unrelated text; weak
# hits are dropped so RAG reports missing knowledge instead of hallucinating.
_MIN_RELEVANCE = 0.05
_RELATIVE_RELEVANCE = 0.30


class KnowledgeService:
    def __init__(
        self,
        documents: DocumentRepository,
        entries: KnowledgeEntryRepository,
        settings: SettingsManager,
        persist_dir: Path | None = None,
    ) -> None:
        self._documents = documents
        self._entries = entries
        self._settings = settings
        self._embedder = HashingEmbedder()
        self._store_dir = persist_dir or paths.knowledge_dir()
        self._store = None  # lazy: chromadb import is slow

    def _vector_store(self):
        if self._store is None:
            from knowledge_base.vector_store import VectorStore

            self._store = VectorStore(self._store_dir)
        return self._store

    # -- ingestion ---------------------------------------------------------
    def ingest_files(
        self, file_paths: list[Path], progress: Callable[[str], None] | None = None
    ) -> list[Document]:
        results: list[Document] = []
        for raw in file_paths:
            path = Path(raw)
            try:
                if progress:
                    progress(path.name)
                results.append(self.ingest_file(path))
            except KnowledgeBaseError:
                raise
            except Exception as exc:  # noqa: BLE001
                raise KnowledgeBaseError(f"Failed to add '{path.name}': {exc}") from exc
        return results

    def ingest_file(self, path: Path) -> Document:
        path = Path(path)
        if not supported_file(path):
            raise KnowledgeBaseError(
                f"Unsupported file type '{path.suffix}'. Use PDF, DOCX, TXT or MD."
            )

        for doc in self._documents.find_by_path(str(path)):
            if doc.status == DocumentStatus.INDEXED.value:
                if self._entries.count_for_document(doc.id) > 0:
                    logger.info("Skipping already indexed file %s", path)
                    return doc
                # Pre-v2 documents have chunks but no structured entries: re-index.
                self._discard_document(doc.id)

        document = self._documents.add(
            filename=path.name,
            path=str(path),
            kind=path.suffix.lower().lstrip("."),
            size=path.stat().st_size if path.exists() else 0,
            verified=False,
        )
        self._documents.set_status(document.id, DocumentStatus.PROCESSING)
        try:
            pages = parse_document(path)
            text = "\n\n".join(page.text for page in pages)
            extracted = extract_entries(
                text,
                filename=path.name,
                default_category=guess_category(path.name),
            )
            if not extracted:
                raise KnowledgeBaseError(f"No usable text found in '{path.name}'.")

            total_chunks = 0
            for item in extracted:
                entry = self._create_indexed_entry(
                    item,
                    source_type=document.kind,
                    source_name=path.name,
                    source_url="",
                    source_document_id=document.id,
                    manual=False,
                )
                total_chunks += entry.chunks

            self._documents.set_status(
                document.id, DocumentStatus.INDEXED, chunks=total_chunks
            )
            document.chunks = total_chunks
            document.status = DocumentStatus.INDEXED.value
            logger.info(
                "Indexed %s (%d entries, %d chunks)",
                path.name,
                len(extracted),
                total_chunks,
            )
            return document
        except Exception as exc:
            message = str(exc)
            self._discard_document(document.id)
            logger.error("Ingestion failed for %s: %s", path.name, message)
            if isinstance(exc, KnowledgeBaseError):
                raise
            raise KnowledgeBaseError(message) from exc

    def import_url(
        self,
        url: str,
        fetcher: Callable[[str], UrlContent] | None = None,
    ) -> list[KnowledgeEntry]:
        cleaned = normalize_url((url or "").strip())
        if not cleaned:
            raise KnowledgeBaseError("Enter a valid http(s) URL.")

        for doc in self._documents.find_by_path(cleaned):
            if doc.status == DocumentStatus.INDEXED.value:
                existing = self._entries.list_for_document(doc.id)
                if existing:
                    logger.info("Skipping already imported URL %s", cleaned)
                    return existing
                self._discard_document(doc.id)

        content = (fetcher or fetch_url)(cleaned)
        if not content.text.strip():
            raise KnowledgeBaseError("No readable text was found at this URL.")

        default_category = _URL_DEFAULT_CATEGORY.get(
            content.kind, "professional_projects"
        )
        extracted = extract_entries(
            content.text,
            filename=content.title or cleaned,
            default_category=default_category,
        )
        if not extracted:
            raise KnowledgeBaseError("No usable knowledge was found at this URL.")

        document = self._documents.add(
            filename=content.title or cleaned,
            path=cleaned,
            kind=content.kind,
            size=0,
            verified=False,
        )
        self._documents.set_status(document.id, DocumentStatus.PROCESSING)
        try:
            source_name = content.title or cleaned
            created: list[KnowledgeEntry] = []
            total_chunks = 0
            for item in extracted:
                entry = self._create_indexed_entry(
                    item,
                    source_type=content.kind,
                    source_name=source_name,
                    source_url=cleaned,
                    source_document_id=document.id,
                    manual=False,
                )
                created.append(entry)
                total_chunks += entry.chunks
            self._documents.set_status(
                document.id, DocumentStatus.INDEXED, chunks=total_chunks
            )
            logger.info("Imported URL %s (%d entries)", cleaned, len(created))
            return created
        except Exception as exc:
            self._discard_document(document.id)
            if isinstance(exc, KnowledgeBaseError):
                raise
            raise KnowledgeBaseError(f"Could not import the URL: {exc}") from exc

    def _create_indexed_entry(
        self,
        item: ExtractedEntry,
        *,
        source_type: str,
        source_name: str,
        source_url: str,
        source_document_id: str | None,
        manual: bool,
    ) -> KnowledgeEntry:
        entry = self._entries.create(
            category=item.category,
            title=item.title,
            content=item.content,
            kind=item.kind,
            tags=item.tags,
            source_type=source_type,
            source_name=source_name,
            source_url=source_url,
            source_document_id=source_document_id,
            meta=item.meta,
        )
        try:
            chunks = self._index_entry(entry)
        except Exception:
            self._vector_store().delete_entry(entry.id)
            self._entries.delete(entry.id)
            raise
        self._entries.set_chunks(entry.id, chunks)
        refreshed = self._entries.get(entry.id)
        return refreshed or entry

    def _index_text(self, entry: KnowledgeEntry) -> str:
        if entry.kind == "qa":
            head = f"Question: {entry.title}\nAnswer: {entry.content}"
            if entry.alternative_questions:
                head += "\nAlternative questions: " + "\n".join(
                    entry.alternative_questions
                )
        else:
            head = f"{entry.title}\n{entry.content}"
        if entry.tags:
            head += "\nTags: " + ", ".join(entry.tags)
        return head

    def _index_entry(self, entry: KnowledgeEntry) -> int:
        text = self._index_text(entry)
        size = self._settings.get_int("kb.chunk_size", 900)
        overlap = self._settings.get_int("kb.chunk_overlap", 150)
        chunks = chunk_text(text, size=size, overlap=overlap)
        if not chunks:
            raise KnowledgeBaseError("This entry has no indexable content.")
        embeddings = self._embedder.embed(chunks)
        source_label = entry.source_name or entry.title
        metadata = {
            "document_id": entry.source_document_id or "",
            "filename": source_label,
            "title": entry.title,
            "category": entry.category,
            "kind": entry.kind,
            "source_type": entry.source_type,
            "source_name": source_label,
            "source_url": entry.source_url,
            "tags": ", ".join(entry.tags),
        }
        store = self._vector_store()
        store.delete_entry(entry.id)
        store.add(entry.id, chunks, embeddings, metadata)
        return len(chunks)

    # -- CRUD --------------------------------------------------------------
    def create_entry(
        self,
        *,
        category: str,
        title: str,
        content: str,
        tags: Iterable[str] | str | None = None,
        alternative_questions: Iterable[str] | str | None = None,
        language: str = "",
        difficulty: str = "",
        allow_duplicate: bool = False,
        meta: dict | None = None,
    ) -> KnowledgeEntry:
        kind = self._validate_entry(category, title, content)
        alternatives = clean_questions(alternative_questions)
        language = (language or "").strip().lower()
        difficulty = (difficulty or "").strip().lower()
        if kind == "qa":
            self._validate_qa_metadata(language, difficulty)
            difficulty = difficulty or "intermediate"
            if not allow_duplicate:
                self._ensure_unique_question(
                    title, exclude_id=None, alternatives=alternatives
                )
        else:
            alternatives, language, difficulty = [], "", ""
        entry = self._entries.create(
            category=category,
            title=title,
            content=content,
            kind=kind,
            tags=clean_tags(tags),
            alternative_questions=alternatives,
            language=language,
            difficulty=difficulty,
            source_type="manual",
            source_name=title.strip(),
            meta=meta or {},
        )
        try:
            chunks = self._index_entry(entry)
        except Exception:
            self._vector_store().delete_entry(entry.id)
            self._entries.delete(entry.id)
            raise
        self._entries.set_chunks(entry.id, chunks)
        refreshed = self._entries.get(entry.id)
        if refreshed is None:  # pragma: no cover - defensive
            raise KnowledgeBaseError("The entry could not be saved.")
        return refreshed

    def update_entry(
        self,
        entry_id: str,
        *,
        category: str,
        title: str,
        content: str,
        tags: Iterable[str] | str | None = None,
        alternative_questions: Iterable[str] | str | None = None,
        language: str | None = None,
        difficulty: str | None = None,
        allow_duplicate: bool = False,
        meta: dict | None = None,
    ) -> KnowledgeEntry:
        existing = self._entries.get(entry_id)
        if existing is None:
            raise ValidationError("This knowledge entry no longer exists.")
        kind = self._validate_entry(category, title, content)
        alternatives = (
            existing.alternative_questions
            if alternative_questions is None
            else clean_questions(alternative_questions)
        )
        resolved_language = (
            existing.language if language is None else (language or "").strip().lower()
        )
        resolved_difficulty = (
            existing.difficulty
            if difficulty is None
            else (difficulty or "").strip().lower()
        )
        if kind == "qa":
            self._validate_qa_metadata(resolved_language, resolved_difficulty)
            resolved_difficulty = resolved_difficulty or "intermediate"
            if not allow_duplicate:
                self._ensure_unique_question(
                    title, exclude_id=entry_id, alternatives=alternatives
                )
        else:
            alternatives, resolved_language, resolved_difficulty = [], "", ""

        source_name = title.strip() if existing.source_type == "manual" else existing.source_name
        updated = self._entries.update(
            entry_id,
            category=category,
            title=title,
            content=content,
            kind=kind,
            tags=clean_tags(tags),
            alternative_questions=alternatives,
            language=resolved_language,
            difficulty=resolved_difficulty,
            source_name=source_name,
            meta=existing.meta if meta is None else meta,
        )
        if updated is None:
            raise ValidationError("This knowledge entry no longer exists.")
        try:
            chunks = self._index_entry(updated)
        except Exception:
            self._entries.update(
                entry_id,
                category=existing.category,
                title=existing.title,
                content=existing.content,
                kind=existing.kind,
                tags=existing.tags,
                alternative_questions=existing.alternative_questions,
                language=existing.language,
                difficulty=existing.difficulty,
                source_name=existing.source_name,
                meta=existing.meta,
            )
            try:
                self._index_entry(existing)
            except Exception:  # noqa: BLE001 - best-effort rollback
                logger.exception("Could not restore index for %s", entry_id)
            raise
        self._entries.set_chunks(entry_id, chunks)
        return self._entries.get(entry_id) or updated

    def delete_entry(self, entry_id: str) -> bool:
        entry = self._entries.get(entry_id)
        if entry is None:
            return False
        self._vector_store().delete_entry(entry.id)
        self._entries.delete(entry.id)
        if entry.source_document_id:
            if self._entries.count_for_document(entry.source_document_id) == 0:
                self._vector_store().delete_document(entry.source_document_id)
                self._documents.delete(entry.source_document_id)
        logger.info("Deleted knowledge entry %s", entry_id)
        return True

    # -- verification ------------------------------------------------------
    def is_entry_verified(
        self,
        entry: KnowledgeEntry,
        document_cache: dict[str, bool] | None = None,
    ) -> bool:
        """Imported sources start unverified; manual/profile entries use meta."""
        if entry.source_document_id:
            document_id = entry.source_document_id
            cache = document_cache if document_cache is not None else {}
            if document_id not in cache:
                document = self._documents.get(document_id)
                cache[document_id] = bool(document.verified) if document else True
            return cache[document_id]
        return bool(entry.meta.get("verified", True))

    def set_entry_verified(
        self,
        entry_id: str,
        verified: bool,
        *,
        meta: dict | None = None,
    ) -> bool:
        entry = self._entries.get(entry_id)
        if entry is None:
            return False
        data = dict(entry.meta)
        data["verified"] = bool(verified)
        if meta:
            data.update(meta)
        self._entries.set_meta(entry_id, data)
        return True

    def set_entry_meta(self, entry_id: str, meta: dict) -> bool:
        entry = self._entries.get(entry_id)
        if entry is None:
            return False
        self._entries.set_meta(entry_id, meta)
        return True

    def set_document_verified(self, document_id: str, verified: bool) -> bool:
        document = self._documents.get(document_id)
        if document is None:
            return False
        self._documents.set_verified(document_id, verified)
        return True

    def entries_for_document(self, document_id: str) -> list[KnowledgeEntry]:
        return self._entries.list_for_document(document_id)

    def _validate_entry(self, category: str, title: str, content: str) -> str:
        if category not in KNOWLEDGE_CATEGORIES:
            raise ValidationError("Unknown knowledge category.")
        title = (title or "").strip()
        content = (content or "").strip()
        if not title or not content:
            raise ValidationError("A title and content are required.")
        if len(title) > 500:
            raise ValidationError("That title is too long.")
        if len(content) > 100_000:
            raise ValidationError("That entry is too long.")
        return "qa" if category in QUESTION_CATEGORIES else "fact"

    @staticmethod
    def _validate_qa_metadata(language: str, difficulty: str) -> None:
        if language and language not in SUPPORTED_LANGUAGES:
            raise ValidationError("Unknown Q&A language.")
        if difficulty and difficulty not in QA_DIFFICULTIES:
            raise ValidationError("Unknown difficulty level.")

    @staticmethod
    def _question_overlap(left: str, right: str) -> float:
        def terms(text: str) -> set[str]:
            return {
                token
                for token in re.findall(r"\w+", (text or "").casefold())
                if token not in _QUESTION_STOPWORDS and len(token) > 1
            }

        first, second = terms(left), terms(right)
        if not first or not second:
            return 0.0
        return len(first & second) / len(first | second)

    def _ensure_unique_question(
        self,
        question: str,
        exclude_id: str | None,
        alternatives: Iterable[str] | None = None,
    ) -> None:
        wanted = {
            normalize_question(text)
            for text in (question, *(alternatives or ()))
            if normalize_question(text)
        }
        for existing in self._entries.list_questions():
            if exclude_id and existing.id == exclude_id:
                continue
            existing_keys = {
                normalize_question(text)
                for text in (existing.title, *existing.alternative_questions)
                if normalize_question(text)
            }
            if wanted & existing_keys:
                raise DuplicateQuestionError(
                    f"A similar interview question already exists: “{existing.title}”",
                    existing_title=existing.title,
                )
        try:
            embedding = self._embedder.embed_one(f"Question: {question.strip()}")
            raw_hits = self._vector_store().query(
                embedding, limit=20, where={"kind": "qa"}
            )
        except Exception as exc:  # noqa: BLE001 - duplicate check is best-effort
            logger.warning("Semantic duplicate check failed: %s", exc)
            return
        for hit in raw_hits:
            entry_id = hit.get("entry_id") or ""
            if not entry_id or entry_id == exclude_id:
                continue
            title = str(hit.get("title") or "")
            title_score = 0.0
            if title:
                title_vector = self._embedder.embed_one(f"Question: {title}")
                title_score = sum(a * b for a, b in zip(embedding, title_vector))
            chunk_score = float(hit.get("score") or 0.0)
            if max(chunk_score, title_score) < _DUPLICATE_SCORE:
                continue
            if self._question_overlap(question, title) < _DUPLICATE_OVERLAP:
                continue
            existing = self._entries.get(entry_id)
            if existing is None:
                continue
            raise DuplicateQuestionError(
                f"A similar interview question already exists: “{existing.title}”",
                existing_title=existing.title,
            )

    # -- retrieval ---------------------------------------------------------
    @staticmethod
    def _relevance_floor(scores: Iterable[float]) -> float:
        values = list(scores)
        top = max(values, default=0.0)
        if top <= 0.0:
            return 1.0
        return max(_MIN_RELEVANCE, top * _RELATIVE_RELEVANCE)

    def find_saved_answer(self, question: str) -> KnowledgeEntry | None:
        question_key = normalize_question(question)
        if not question_key:
            return None
        return self._entries.find_by_question_key(question_key)

    def search(
        self,
        query: str,
        limit: int | None = None,
        *,
        verified_only: bool = False,
        categories: Iterable[str] | None = None,
        apply_floor: bool = True,
    ) -> list[RetrievedChunk]:
        text = (query or "").strip()
        if not text:
            return []
        top_k = limit or max(1, self._settings.get_int("kb.top_k", 4))
        where = None
        if categories:
            values = [item for item in dict.fromkeys(categories) if item]
            if values:
                where = {"category": {"$in": values}}
        embedding = self._embedder.embed_one(text)
        raw_hits = self._vector_store().query(
            embedding,
            limit=top_k * 4 if (verified_only or where) else top_k,
            where=where,
        )
        hits = raw_hits
        if verified_only:
            document_cache: dict[str, bool] = {}
            hits = []
            for hit in raw_hits:
                entry = self._entries.get(hit.get("entry_id", ""))
                if entry is None:
                    continue
                if self.is_entry_verified(entry, document_cache):
                    hits.append(hit)
        floor = (
            self._relevance_floor(float(hit.get("score") or 0.0) for hit in hits)
            if apply_floor
            else 0.0
        )
        results: list[RetrievedChunk] = []
        for hit in hits:
            score = float(hit.get("score") or 0.0)
            if score < floor:
                continue
            results.append(
                RetrievedChunk(
                    document_id=hit["document_id"],
                    filename=hit["source_name"] or hit["filename"],
                    text=hit["text"],
                    score=hit["score"],
                    entry_id=hit.get("entry_id", ""),
                    title=hit.get("title", ""),
                    category=hit.get("category", ""),
                    kind=hit.get("kind", "fact") or "fact",
                    source_type=hit.get("source_type", ""),
                    source_url=hit.get("source_url", ""),
                )
            )
            if len(results) >= top_k:
                break
        return results

    def search_verified(
        self, query: str, limit: int | None = None
    ) -> list[RetrievedChunk]:
        return self.search(query, limit=limit, verified_only=True)

    def search_in_categories(
        self,
        query: str,
        categories: Iterable[str],
        limit: int | None = None,
        *,
        verified_only: bool = True,
    ) -> list[RetrievedChunk]:
        return self.search(
            query,
            limit=limit,
            verified_only=verified_only,
            categories=categories,
            apply_floor=False,
        )

    def search_entries(
        self, query: str, category: str = "", limit: int = 20
    ) -> list[KnowledgeHit]:
        text = (query or "").strip()
        if not text:
            return []
        if category and category not in KNOWLEDGE_CATEGORIES:
            category = ""
        embedding = self._embedder.embed_one(text)
        where = {"category": category} if category else None
        raw_hits = self._vector_store().query(
            embedding, limit=max(30, min(120, limit * 4)), where=where
        )
        best: dict[str, tuple[float, str]] = {}
        for hit in raw_hits:
            entry_id = hit.get("entry_id") or ""
            if not entry_id:
                continue
            score = float(hit.get("score") or 0.0)
            previous = best.get(entry_id)
            if previous is None or score > previous[0]:
                best[entry_id] = (score, hit.get("text") or "")
        floor = self._relevance_floor(score for score, _ in best.values())
        results: list[KnowledgeHit] = []
        for entry_id, (score, snippet) in sorted(
            best.items(), key=lambda item: item[1][0], reverse=True
        ):
            if score < floor:
                continue
            entry = self._entries.get(entry_id)
            if entry is None:
                continue
            if category and entry.category != category:
                continue
            compact = " ".join(snippet.split())
            results.append(
                KnowledgeHit(
                    entry=entry,
                    score=score,
                    snippet=compact[:260],
                )
            )
            if len(results) >= max(1, limit):
                break
        return results

    # -- management --------------------------------------------------------
    def list_entries(self, category: str = "") -> list[KnowledgeEntry]:
        return self._entries.list_all(category=category)

    def list_questions(self) -> list[KnowledgeEntry]:
        return self._entries.list_questions()

    def get_entry(self, entry_id: str) -> KnowledgeEntry | None:
        return self._entries.get(entry_id)

    def entry_stats(self) -> tuple[int, int]:
        return self._entries.count(), self._entries.total_chunks()

    def stats(self) -> tuple[int, int]:
        docs = self._documents.list_all()
        return len(docs), self._entries.total_chunks()

    def list_documents(self) -> list[Document]:
        return self._documents.list_all()

    def remove(self, document_id: str) -> None:
        self._vector_store().delete_document(document_id)
        self._entries.delete_for_document(document_id)
        self._documents.delete(document_id)

    def _discard_document(self, document_id: str) -> None:
        try:
            self._vector_store().delete_document(document_id)
        except Exception:  # noqa: BLE001 - cleanup is best-effort
            logger.exception("Could not remove vectors for document %s", document_id)
        try:
            self._entries.delete_for_document(document_id)
            self._documents.delete(document_id)
        except Exception:  # noqa: BLE001
            logger.exception("Could not remove document %s", document_id)

    @staticmethod
    def supported_extensions() -> set[str]:
        return set(SUPPORTED_EXTENSIONS)
