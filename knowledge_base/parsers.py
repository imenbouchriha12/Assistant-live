"""Text extraction for PDF, DOCX, TXT and Markdown files."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from core.exceptions import KnowledgeBaseError

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_FILE_SIZE = 30 * 1024 * 1024  # 30 MB


@dataclass(slots=True)
class ParsedPage:
    page: int
    text: str


def supported_file(path: Path) -> bool:
    return path.suffix.lower() in SUPPORTED_EXTENSIONS


def _parse_pdf(path: Path) -> list[ParsedPage]:
    try:
        import fitz  # PyMuPDF
    except ImportError as exc:  # pragma: no cover
        raise KnowledgeBaseError("PDF support is unavailable (PyMuPDF missing).") from exc

    try:
        pages: list[ParsedPage] = []
        with fitz.open(path) as document:
            if document.needs_pass:
                raise KnowledgeBaseError("This PDF is password protected.")
            for index, page in enumerate(document, start=1):
                text = page.get_text("text") or ""
                if text.strip():
                    pages.append(ParsedPage(page=index, text=text))
        return pages
    except KnowledgeBaseError:
        raise
    except Exception as exc:  # noqa: BLE001 - PyMuPDF raises its own error type
        raise KnowledgeBaseError(f"Could not read PDF '{path.name}': {exc}") from exc


def _parse_docx(path: Path) -> list[ParsedPage]:
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise KnowledgeBaseError("DOCX support is unavailable (python-docx missing).") from exc

    try:
        document = docx.Document(str(path))
    except Exception as exc:  # noqa: BLE001 - python-docx wraps zip errors loosely
        raise KnowledgeBaseError(f"Could not read DOCX '{path.name}': {exc}") from exc

    blocks: list[str] = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
            if cells:
                blocks.append(" | ".join(cells))
    text = "\n\n".join(blocks)
    return [ParsedPage(page=1, text=text)] if text.strip() else []


def _parse_text(path: Path) -> list[ParsedPage]:
    for encoding in ("utf-8-sig", "utf-8", "latin-1"):
        try:
            text = path.read_text(encoding=encoding)
            return [ParsedPage(page=1, text=text)] if text.strip() else []
        except UnicodeDecodeError:
            continue
        except OSError as exc:
            raise KnowledgeBaseError(f"Could not read '{path.name}': {exc}") from exc
    raise KnowledgeBaseError(f"Could not decode text file '{path.name}'.")


def parse_document(path: Path) -> list[ParsedPage]:
    path = Path(path)
    if not path.exists():
        raise KnowledgeBaseError(f"File not found: {path.name}")
    if not supported_file(path):
        raise KnowledgeBaseError(
            f"Unsupported file type '{path.suffix}'. Use PDF, DOCX, TXT or MD."
        )
    if path.stat().st_size > MAX_FILE_SIZE:
        raise KnowledgeBaseError(f"'{path.name}' exceeds the 30 MB limit.")
    if path.stat().st_size == 0:
        raise KnowledgeBaseError(f"'{path.name}' is empty.")

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        pages = _parse_pdf(path)
    elif suffix == ".docx":
        pages = _parse_docx(path)
    else:
        pages = _parse_text(path)

    if not any(page.text.strip() for page in pages):
        raise KnowledgeBaseError(f"No readable text found in '{path.name}'.")
    return pages
