"""Dialogs for creating, editing, previewing and importing knowledge entries."""

from __future__ import annotations

from urllib.parse import urlparse

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from config.constants import KNOWLEDGE_CATEGORIES, QUESTION_CATEGORIES
from core.exceptions import DuplicateQuestionError, KnowledgeBaseError, ValidationError
from knowledge_base.url_importer import detect_url_kind, normalize_url
from models.entities import KnowledgeEntry
from services.knowledge_service import KnowledgeService
from ui.dialogs.confirm import ConfirmDialog
from ui.utils import format_datetime


def category_label(tr, slug: str) -> str:
    return tr.tr(f"knowledge.category.{slug}")


def source_display(tr, entry: KnowledgeEntry) -> str:
    if entry.source_type == "manual":
        return tr.tr("knowledge.source_manual")
    return entry.source_name or entry.source_url or entry.source_type.upper()


class EntryEditorDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        tr,
        knowledge: KnowledgeService,
        entry: KnowledgeEntry | None = None,
        default_category: str = "professional_projects",
    ) -> None:
        super().__init__(parent)
        self._tr = tr
        self._knowledge = knowledge
        self._entry = entry
        self.saved_entry: KnowledgeEntry | None = None
        self.setWindowTitle(
            tr.tr("knowledge.edit_entry_title" if entry else "knowledge.new_entry_title")
        )
        self.setModal(True)
        self.setMinimumWidth(580)
        self.resize(640, 660)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        heading = QLabel(
            tr.tr("knowledge.edit_entry_title" if entry else "knowledge.new_entry_title")
        )
        heading.setObjectName("EmptyTitle")
        layout.addWidget(heading)

        self.category_label = QLabel(tr.tr("knowledge.field_category"))
        self.category_label.setObjectName("FormLabel")
        layout.addWidget(self.category_label)
        self.category_combo = QComboBox()
        for slug in KNOWLEDGE_CATEGORIES:
            self.category_combo.addItem(category_label(tr, slug), slug)
        target = entry.category if entry else default_category
        index = self.category_combo.findData(target)
        if index >= 0:
            self.category_combo.setCurrentIndex(index)
        layout.addWidget(self.category_combo)

        self.title_label = QLabel()
        self.title_label.setObjectName("FormLabel")
        layout.addWidget(self.title_label)
        self.title_edit = QLineEdit()
        layout.addWidget(self.title_edit)

        self.content_label = QLabel()
        self.content_label.setObjectName("FormLabel")
        layout.addWidget(self.content_label)
        self.content_edit = QPlainTextEdit()
        self.content_edit.setMinimumHeight(200)
        self.content_edit.setTabChangesFocus(True)
        layout.addWidget(self.content_edit, 1)

        self.tags_label = QLabel(tr.tr("knowledge.field_tags"))
        self.tags_label.setObjectName("FormLabel")
        layout.addWidget(self.tags_label)
        self.tags_edit = QLineEdit()
        self.tags_edit.setPlaceholderText(tr.tr("knowledge.tags_placeholder"))
        layout.addWidget(self.tags_edit)

        self.hint = QLabel(tr.tr("knowledge.category_hint"))
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        if entry is not None and entry.source_type != "manual":
            self.source_hint = QLabel(
                tr.tr("knowledge.source_value", source=source_display(tr, entry))
            )
            self.source_hint.setObjectName("Hint")
            self.source_hint.setWordWrap(True)
            layout.addWidget(self.source_hint)

        self.error_label = QLabel()
        self.error_label.setObjectName("FormError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton(tr.tr("common.cancel"))
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.save_button = QPushButton(tr.tr("common.save"))
        self.save_button.setObjectName("Primary")
        self.save_button.setCursor(Qt.PointingHandCursor)
        self.save_button.setDefault(True)
        self.save_button.clicked.connect(self._save)
        buttons.addWidget(self.save_button)
        layout.addLayout(buttons)

        if entry is not None:
            self.title_edit.setText(entry.title)
            self.content_edit.setPlainText(entry.content)
            self.tags_edit.setText(", ".join(entry.tags))
        self.category_combo.currentIndexChanged.connect(self._sync_mode)
        self._sync_mode()

    def _current_category(self) -> str:
        return str(self.category_combo.currentData() or "")

    def _sync_mode(self) -> None:
        is_question = self._current_category() in QUESTION_CATEGORIES
        self.title_label.setText(
            self._tr.tr("knowledge.field_question" if is_question else "knowledge.field_title")
        )
        self.content_label.setText(
            self._tr.tr("knowledge.field_answer" if is_question else "knowledge.field_content")
        )
        if is_question:
            self.title_edit.setPlaceholderText(self._tr.tr("knowledge.question_placeholder"))
            self.content_edit.setPlaceholderText(self._tr.tr("knowledge.answer_placeholder"))
        else:
            self.title_edit.setPlaceholderText(self._tr.tr("knowledge.title_placeholder"))
            self.content_edit.setPlaceholderText(self._tr.tr("knowledge.content_placeholder"))

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _save(self) -> None:
        self.error_label.setVisible(False)
        category = self._current_category()
        title = self.title_edit.text().strip()
        content = self.content_edit.toPlainText().strip()
        if not title or not content:
            self._show_error(self._tr.tr("knowledge.required"))
            return
        tags = self.tags_edit.text()
        allow_duplicate = False
        while True:
            try:
                if self._entry is None:
                    saved = self._knowledge.create_entry(
                        category=category,
                        title=title,
                        content=content,
                        tags=tags,
                        allow_duplicate=allow_duplicate,
                    )
                else:
                    saved = self._knowledge.update_entry(
                        self._entry.id,
                        category=category,
                        title=title,
                        content=content,
                        tags=tags,
                        allow_duplicate=allow_duplicate,
                    )
            except DuplicateQuestionError as exc:
                existing = exc.existing_title or str(exc)
                confirmed = ConfirmDialog.ask(
                    self,
                    self._tr.tr("knowledge.duplicate_title"),
                    self._tr.tr("knowledge.duplicate_body", question=existing),
                    self._tr.tr("knowledge.add_anyway"),
                    self._tr.tr("common.cancel"),
                    danger=False,
                )
                if not confirmed:
                    return
                allow_duplicate = True
                continue
            except (ValidationError, KnowledgeBaseError) as exc:
                self._show_error(str(exc))
                return
            except Exception as exc:  # noqa: BLE001 - keep the dialog open on unexpected errors
                self._show_error(f"{self._tr.tr('common.error')} ({exc.__class__.__name__})")
                return
            self.saved_entry = saved
            self.accept()
            return


class EntryPreviewDialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        tr,
        entry: KnowledgeEntry,
        score: float | None = None,
    ) -> None:
        super().__init__(parent)
        self._tr = tr
        self.entry = entry
        self.action: str | None = None
        self.setWindowTitle(tr.tr("knowledge.preview_title"))
        self.setModal(True)
        self.setMinimumWidth(620)
        self.resize(680, 620)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        title = QLabel(entry.title)
        title.setObjectName("EmptyTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        meta = QHBoxLayout()
        meta.setSpacing(8)
        category = QLabel(category_label(tr, entry.category))
        category.setObjectName("Pill")
        category.setProperty("kind", "accent")
        meta.addWidget(category, 0, Qt.AlignVCenter)
        if score is not None:
            match = QLabel(tr.tr("knowledge.match_value", score=round(score * 100)))
            match.setObjectName("Pill")
            meta.addWidget(match, 0, Qt.AlignVCenter)
        meta.addStretch(1)
        if entry.tags:
            tags = QLabel(", ".join(entry.tags))
            tags.setObjectName("Pill")
            meta.addWidget(tags, 0, Qt.AlignVCenter)
        layout.addLayout(meta)

        source = source_display(tr, entry)
        source_text = tr.tr("knowledge.source_value", source=source)
        if entry.source_url and entry.source_url not in source:
            source_text += f" · {entry.source_url}"
        source_label = QLabel(source_text)
        source_label.setObjectName("Hint")
        source_label.setWordWrap(True)
        layout.addWidget(source_label)

        updated = QLabel(
            tr.tr(
                "knowledge.updated_value",
                date=format_datetime(entry.updated_at, tr.language),
                chunks=entry.chunks,
            )
        )
        updated.setObjectName("Hint")
        layout.addWidget(updated)

        body = QTextBrowser()
        body.setObjectName("PreviewBody")
        body.setOpenExternalLinks(True)
        body.setMarkdown(entry.content)
        layout.addWidget(body, 1)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        delete = QPushButton(tr.tr("knowledge.delete_entry"))
        delete.setObjectName("Danger")
        delete.clicked.connect(lambda: self._finish("delete"))
        buttons.addWidget(delete)
        buttons.addStretch(1)
        close = QPushButton(tr.tr("common.close"))
        close.setObjectName("Ghost")
        close.clicked.connect(self.reject)
        buttons.addWidget(close)
        edit = QPushButton(tr.tr("knowledge.edit"))
        edit.setObjectName("Primary")
        edit.setCursor(Qt.PointingHandCursor)
        edit.clicked.connect(lambda: self._finish("edit"))
        buttons.addWidget(edit)
        layout.addLayout(buttons)

    def _finish(self, action: str) -> None:
        self.action = action
        self.accept()


class UrlImportDialog(QDialog):
    def __init__(self, parent: QWidget | None, tr) -> None:
        super().__init__(parent)
        self._tr = tr
        self.url = ""
        self.setWindowTitle(tr.tr("knowledge.url_title"))
        self.setModal(True)
        self.setMinimumWidth(540)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        heading = QLabel(tr.tr("knowledge.url_title"))
        heading.setObjectName("EmptyTitle")
        layout.addWidget(heading)

        hint = QLabel(tr.tr("knowledge.url_hint"))
        hint.setObjectName("Muted")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        label = QLabel(tr.tr("knowledge.url_label"))
        label.setObjectName("FormLabel")
        layout.addWidget(label)
        self.url_edit = QLineEdit()
        self.url_edit.setPlaceholderText(tr.tr("knowledge.url_placeholder"))
        layout.addWidget(self.url_edit)

        self.detected = QLabel()
        self.detected.setObjectName("Hint")
        layout.addWidget(self.detected)

        self.error_label = QLabel()
        self.error_label.setObjectName("FormError")
        self.error_label.setWordWrap(True)
        self.error_label.setVisible(False)
        layout.addWidget(self.error_label)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton(tr.tr("common.cancel"))
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.import_button = QPushButton(tr.tr("knowledge.url_import"))
        self.import_button.setObjectName("Primary")
        self.import_button.setCursor(Qt.PointingHandCursor)
        self.import_button.setDefault(True)
        self.import_button.clicked.connect(self._accept)
        buttons.addWidget(self.import_button)
        layout.addLayout(buttons)

        self.url_edit.textChanged.connect(self._sync_detection)
        self._sync_detection("")

    def _sync_detection(self, text: str) -> None:
        kind = detect_url_kind(text)
        key = {
            "github_repo": "knowledge.url_kind_github_repo",
            "github_profile": "knowledge.url_kind_github_profile",
        }.get(kind, "knowledge.url_kind_portfolio")
        self.detected.setText(self._tr.tr("knowledge.url_detected", kind=self._tr.tr(key)))

    def _accept(self) -> None:
        raw = normalize_url(self.url_edit.text())
        parsed = urlparse(raw)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            self.error_label.setText(self._tr.tr("knowledge.url_invalid"))
            self.error_label.setVisible(True)
            return
        self.url = raw
        self.accept()
