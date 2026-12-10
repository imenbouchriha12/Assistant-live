"""Dialogs for creating, editing and previewing prepared interview answers."""

from __future__ import annotations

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

from config.constants import (
    LANGUAGE_LABELS,
    QA_DIFFICULTIES,
    QUESTION_CATEGORIES,
    SUPPORTED_LANGUAGES,
)
from core.exceptions import DuplicateQuestionError, KnowledgeBaseError, ValidationError
from models.entities import KnowledgeEntry
from services.knowledge_service import KnowledgeService
from services.qa_memory_service import detect_language
from ui.dialogs.confirm import ConfirmDialog
from ui.dialogs.knowledge import category_label, source_display
from ui.utils import format_datetime


def difficulty_label(tr, slug: str) -> str:
    return tr.tr(f"qa.difficulty.{slug or 'intermediate'}")


class QADialog(QDialog):
    def __init__(
        self,
        parent: QWidget | None,
        tr,
        knowledge: KnowledgeService,
        entry: KnowledgeEntry | None = None,
        default_category: str = "hr_questions",
        default_language: str = "",
    ) -> None:
        super().__init__(parent)
        self._tr = tr
        self._knowledge = knowledge
        self._entry = entry
        self._syncing = False
        self._language_touched = False
        self.saved_entry: KnowledgeEntry | None = None
        key = "qa.edit_title" if entry else "qa.new_title"
        self.setWindowTitle(tr.tr(key))
        self.setModal(True)
        self.setMinimumWidth(620)
        self.resize(680, 760)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(9)

        heading = QLabel(tr.tr(key))
        heading.setObjectName("EmptyTitle")
        layout.addWidget(heading)

        self.question_label = QLabel(tr.tr("qa.field_question"))
        self.question_label.setObjectName("FormLabel")
        layout.addWidget(self.question_label)
        self.question_edit = QLineEdit()
        self.question_edit.setPlaceholderText(tr.tr("qa.question_placeholder"))
        layout.addWidget(self.question_edit)

        self.answer_label = QLabel(tr.tr("qa.field_answer"))
        self.answer_label.setObjectName("FormLabel")
        layout.addWidget(self.answer_label)
        self.answer_edit = QPlainTextEdit()
        self.answer_edit.setMinimumHeight(180)
        self.answer_edit.setPlaceholderText(tr.tr("qa.answer_placeholder"))
        self.answer_edit.setTabChangesFocus(True)
        layout.addWidget(self.answer_edit, 1)

        self.alternatives_label = QLabel(tr.tr("qa.field_alternatives"))
        self.alternatives_label.setObjectName("FormLabel")
        layout.addWidget(self.alternatives_label)
        self.alternatives_edit = QPlainTextEdit()
        self.alternatives_edit.setMinimumHeight(78)
        self.alternatives_edit.setPlaceholderText(tr.tr("qa.alternatives_placeholder"))
        self.alternatives_edit.setTabChangesFocus(True)
        layout.addWidget(self.alternatives_edit)
        hint = QLabel(tr.tr("qa.alternatives_hint"))
        hint.setObjectName("Hint")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        meta_row = QHBoxLayout()
        meta_row.setSpacing(12)
        category_block = QVBoxLayout()
        category_block.setSpacing(4)
        self.category_label = QLabel(tr.tr("qa.field_category"))
        self.category_label.setObjectName("FormLabel")
        category_block.addWidget(self.category_label)
        self.category_combo = QComboBox()
        for slug in sorted(QUESTION_CATEGORIES):
            self.category_combo.addItem(category_label(tr, slug), slug)
        category_block.addWidget(self.category_combo)
        meta_row.addLayout(category_block, 1)

        language_block = QVBoxLayout()
        language_block.setSpacing(4)
        self.language_label = QLabel(tr.tr("qa.field_language"))
        self.language_label.setObjectName("FormLabel")
        language_block.addWidget(self.language_label)
        self.language_combo = QComboBox()
        for code in SUPPORTED_LANGUAGES:
            self.language_combo.addItem(LANGUAGE_LABELS[code], code)
        language_block.addWidget(self.language_combo)
        meta_row.addLayout(language_block, 1)

        difficulty_block = QVBoxLayout()
        difficulty_block.setSpacing(4)
        self.difficulty_label = QLabel(tr.tr("qa.field_difficulty"))
        self.difficulty_label.setObjectName("FormLabel")
        difficulty_block.addWidget(self.difficulty_label)
        self.difficulty_combo = QComboBox()
        for slug in QA_DIFFICULTIES:
            self.difficulty_combo.addItem(difficulty_label(tr, slug), slug)
        difficulty_block.addWidget(self.difficulty_combo)
        meta_row.addLayout(difficulty_block, 1)
        layout.addLayout(meta_row)

        self.keywords_label = QLabel(tr.tr("qa.field_keywords"))
        self.keywords_label.setObjectName("FormLabel")
        layout.addWidget(self.keywords_label)
        self.keywords_edit = QLineEdit()
        self.keywords_edit.setPlaceholderText(tr.tr("qa.keywords_placeholder"))
        layout.addWidget(self.keywords_edit)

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

        self._syncing = True
        if entry is not None:
            target_category = entry.category
            self.question_edit.setText(entry.title)
            self.answer_edit.setPlainText(entry.content)
            self.alternatives_edit.setPlainText("\n".join(entry.alternative_questions))
            self.keywords_edit.setText(", ".join(entry.tags))
            if entry.language in SUPPORTED_LANGUAGES:
                self.language_combo.setCurrentIndex(
                    self.language_combo.findData(entry.language)
                )
                self._language_touched = True
            difficulty = entry.difficulty or "intermediate"
            index = self.difficulty_combo.findData(difficulty)
            if index >= 0:
                self.difficulty_combo.setCurrentIndex(index)
        else:
            target_category = (
                default_category
                if default_category in QUESTION_CATEGORIES
                else "hr_questions"
            )
            index = self.language_combo.findData(default_language)
            if index >= 0:
                self.language_combo.setCurrentIndex(index)
            index = self.difficulty_combo.findData("intermediate")
            if index >= 0:
                self.difficulty_combo.setCurrentIndex(index)
        category_index = self.category_combo.findData(target_category)
        if category_index >= 0:
            self.category_combo.setCurrentIndex(category_index)
        self._syncing = False

        self.question_edit.textEdited.connect(self._on_question_edited)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)

    def _on_question_edited(self, text: str) -> None:
        if self._language_touched or self._syncing:
            return
        detected = detect_language(text)
        index = self.language_combo.findData(detected)
        if index >= 0 and index != self.language_combo.currentIndex():
            self._syncing = True
            self.language_combo.setCurrentIndex(index)
            self._syncing = False

    def _on_language_changed(self, _index: int) -> None:
        if not self._syncing:
            self._language_touched = True

    def _show_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _save(self) -> None:
        self.error_label.setVisible(False)
        question = self.question_edit.text().strip()
        answer = self.answer_edit.toPlainText().strip()
        if not question or not answer:
            self._show_error(self._tr.tr("qa.required"))
            return
        alternatives = [
            line.strip()
            for line in self.alternatives_edit.toPlainText().splitlines()
            if line.strip()
        ]
        category = str(self.category_combo.currentData() or "hr_questions")
        language = str(self.language_combo.currentData() or "")
        difficulty = str(self.difficulty_combo.currentData() or "intermediate")
        keywords = self.keywords_edit.text()
        allow_duplicate = False
        while True:
            try:
                if self._entry is None:
                    saved = self._knowledge.create_entry(
                        category=category,
                        title=question,
                        content=answer,
                        tags=keywords,
                        alternative_questions=alternatives,
                        language=language,
                        difficulty=difficulty,
                        allow_duplicate=allow_duplicate,
                    )
                else:
                    saved = self._knowledge.update_entry(
                        self._entry.id,
                        category=category,
                        title=question,
                        content=answer,
                        tags=keywords,
                        alternative_questions=alternatives,
                        language=language,
                        difficulty=difficulty,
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
            except Exception as exc:  # noqa: BLE001 - keep the dialog open
                self._show_error(
                    f"{self._tr.tr('common.error')} ({exc.__class__.__name__})"
                )
                return
            self.saved_entry = saved
            self.accept()
            return


class QAPreviewDialog(QDialog):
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
        self.setWindowTitle(tr.tr("qa.preview_title"))
        self.setModal(True)
        self.setMinimumWidth(640)
        self.resize(700, 660)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(9)

        title = QLabel(entry.title)
        title.setObjectName("EmptyTitle")
        title.setWordWrap(True)
        layout.addWidget(title)

        meta = QHBoxLayout()
        meta.setSpacing(8)
        for text, kind in (
            (category_label(tr, entry.category), "accent"),
            (LANGUAGE_LABELS.get(entry.language, tr.tr("qa.language_unspecified")), ""),
            (difficulty_label(tr, entry.difficulty), ""),
        ):
            pill = QLabel(text)
            pill.setObjectName("Pill")
            pill.setProperty("kind", kind)
            meta.addWidget(pill, 0, Qt.AlignVCenter)
        if score is not None:
            match = QLabel(tr.tr("qa.match_value", score=round(score * 100)))
            match.setObjectName("Pill")
            match.setProperty("kind", "ok" if score >= 0.5 else "")
            meta.addWidget(match, 0, Qt.AlignVCenter)
        meta.addStretch(1)
        layout.addLayout(meta)

        source = source_display(tr, entry)
        source_label = QLabel(tr.tr("knowledge.source_value", source=source))
        source_label.setObjectName("Hint")
        source_label.setWordWrap(True)
        layout.addWidget(source_label)

        if entry.alternative_questions:
            alternatives_title = QLabel(tr.tr("qa.alternatives_title"))
            alternatives_title.setObjectName("FormLabel")
            layout.addWidget(alternatives_title)
            alternatives = QLabel(
                "\n".join(f"• {question}" for question in entry.alternative_questions)
            )
            alternatives.setObjectName("Hint")
            alternatives.setWordWrap(True)
            layout.addWidget(alternatives)

        if entry.tags:
            keywords = QLabel(", ".join(entry.tags))
            keywords.setObjectName("Hint")
            keywords.setWordWrap(True)
            layout.addWidget(keywords)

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
