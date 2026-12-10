"""Q&A memory management: search, edit, import and export prepared answers."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QProgressBar,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config.constants import (
    LANGUAGE_LABELS,
    QA_DIFFICULTIES,
    QUESTION_CATEGORIES,
    SUPPORTED_LANGUAGES,
)
from models.entities import KnowledgeEntry
from services.container import ServiceContainer
from services.qa_memory_service import ImportResult
from ui import icons
from ui.base import (
    BasePage,
    PageHeader,
    StatusPill,
    icon_button,
    primary_button,
    secondary_button,
)
from ui.dialogs.confirm import ConfirmDialog
from ui.dialogs.knowledge import category_label
from ui.dialogs.practice import PracticeDialog
from ui.dialogs.qa import QADialog, QAPreviewDialog, difficulty_label
from ui.theme import COLORS
from ui.utils import format_datetime


class QAPage(BasePage):
    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._entries: list[KnowledgeEntry] = []
        self._scores: dict[str, float] = {}
        self._query = ""
        self._category = ""
        self._language = ""
        self._difficulty = ""
        self._total = 0
        self._busy = False
        self._search_task = None
        self._import_task = None
        self._export_task = None
        self._delete_task = None

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self._start_search)

        self._build_ui()
        self.reload()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 16)
        layout.setSpacing(12)

        self.header = PageHeader(self._tr, "qa.title", "qa.subtitle")
        self.stats_pill = StatusPill()
        self.stats_pill.set_kind("accent", "")
        self.header.add_action(self.stats_pill)

        self.practice_button = secondary_button("", "play")
        self.practice_button.clicked.connect(self._start_practice)
        self.header.add_action(self.practice_button)

        self.import_button = icon_button(
            "upload", self._tr.tr("qa.import"), COLORS["MUTED"], 16
        )
        self.import_button.clicked.connect(self._import_answers)
        self.header.add_action(self.import_button)
        self.export_button = icon_button(
            "download", self._tr.tr("qa.export"), COLORS["MUTED"], 16
        )
        self.export_button.clicked.connect(self._export_answers)
        self.header.add_action(self.export_button)

        self.add_button = primary_button("", "plus")
        self.add_button.clicked.connect(self._add_answer)
        self.header.add_action(self.add_button)
        layout.addWidget(self.header)

        self.busy_bar = QProgressBar()
        self.busy_bar.setObjectName("Busy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setVisible(False)
        layout.addWidget(self.busy_bar)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(8)
        self.search_edit = QLineEdit()
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.addAction(
            icons.icon("search", COLORS["FAINT"], 15), QLineEdit.LeadingPosition
        )
        self.search_edit.textChanged.connect(self._on_search_text)
        toolbar.addWidget(self.search_edit, 1)

        self.category_filter = QComboBox()
        self.category_filter.setMinimumWidth(190)
        self.category_filter.addItem("", "")
        for slug in sorted(QUESTION_CATEGORIES):
            self.category_filter.addItem("", slug)
        self.category_filter.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.category_filter)

        self.language_filter = QComboBox()
        self.language_filter.setMinimumWidth(130)
        self.language_filter.addItem("", "")
        for code in SUPPORTED_LANGUAGES:
            self.language_filter.addItem(LANGUAGE_LABELS[code], code)
        self.language_filter.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.language_filter)

        self.difficulty_filter = QComboBox()
        self.difficulty_filter.setMinimumWidth(140)
        self.difficulty_filter.addItem("", "")
        for slug in QA_DIFFICULTIES:
            self.difficulty_filter.addItem("", slug)
        self.difficulty_filter.currentIndexChanged.connect(self._on_filter_changed)
        toolbar.addWidget(self.difficulty_filter)
        layout.addLayout(toolbar)

        self.stack = QStackedWidget()
        self.empty_state = self._build_empty_state()
        self.table_card = self._build_table_card()
        self.stack.addWidget(self.empty_state)
        self.stack.addWidget(self.table_card)
        layout.addWidget(self.stack, 1)

        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

    def _build_empty_state(self) -> QWidget:
        wrapper = QWidget()
        outer = QVBoxLayout(wrapper)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addStretch(1)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(28, 26, 28, 26)
        card_layout.setSpacing(10)

        icon_label = QLabel()
        icon_label.setPixmap(icons.pixmap("layers", COLORS["ACCENT_HOVER"], 36))
        icon_label.setAlignment(Qt.AlignCenter)
        card_layout.addWidget(icon_label, 0, Qt.AlignCenter)

        self.empty_title = QLabel()
        self.empty_title.setObjectName("EmptyTitle")
        self.empty_title.setAlignment(Qt.AlignCenter)
        self.empty_title.setWordWrap(True)
        card_layout.addWidget(self.empty_title)

        self.empty_body = QLabel()
        self.empty_body.setObjectName("EmptyBody")
        self.empty_body.setAlignment(Qt.AlignCenter)
        self.empty_body.setWordWrap(True)
        self.empty_body.setMaximumWidth(620)
        card_layout.addWidget(self.empty_body, 0, Qt.AlignCenter)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        self.empty_add_button = primary_button("", "plus")
        self.empty_add_button.clicked.connect(self._add_answer)
        button_row.addWidget(self.empty_add_button)
        button_row.addStretch(1)
        card_layout.addLayout(button_row)

        outer.addWidget(card)
        outer.addStretch(1)
        return wrapper

    def _build_table_card(self) -> QWidget:
        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(8, 6, 8, 8)
        card_layout.setSpacing(0)

        self.table = QTableWidget(0, 6)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.itemDoubleClicked.connect(self._on_item_double_clicked)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 118)
        self.table.setColumnWidth(5, 108)
        card_layout.addWidget(self.table, 1)

        self.empty_label = QLabel()
        self.empty_label.setObjectName("EmptyBody")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setContentsMargins(24, 40, 24, 40)
        card_layout.addWidget(self.empty_label, 1)
        return card

    # -- data --------------------------------------------------------------
    def _update_stats(self) -> None:
        self._total = len(self.services.knowledge.list_questions())
        self.stats_pill.setText(self._tr.tr("qa.stats", count=self._total))
        self.stats_pill.setVisible(self._total > 0)
        self.practice_button.setEnabled(self._total > 0)

    def reload(self) -> None:
        self._update_stats()
        self._start_search()

    def _on_search_text(self, text: str) -> None:
        self._query = text.strip()
        if not text.strip():
            self._search_timer.stop()
            self._start_search()
            return
        self._search_timer.start()

    def _on_filter_changed(self) -> None:
        self._category = str(self.category_filter.currentData() or "")
        self._language = str(self.language_filter.currentData() or "")
        self._difficulty = str(self.difficulty_filter.currentData() or "")
        self._start_search()

    def _start_search(self) -> None:
        if self._search_task is not None:
            self._search_task.cancel()
            self._search_task = None
        self._query = self.search_edit.text().strip()
        handle = self.services.runner.submit_blocking(
            self.services.memory.search,
            self._query,
            self._category,
            self._language,
            self._difficulty,
        )
        self._search_task = handle
        handle.succeeded.connect(self._on_search_done)
        handle.failed.connect(self._on_search_failed)
        handle.finished.connect(self._on_search_finished)

    def _on_search_done(self, hits) -> None:
        if self.sender() is not self._search_task:
            return
        self._entries = [hit.entry for hit in hits]
        self._scores = {hit.entry.id: hit.score for hit in hits}
        self._render()

    def _on_search_failed(self, message: str) -> None:
        if self.sender() is not self._search_task:
            return
        self.notify.emit(message, "error")

    def _on_search_finished(self) -> None:
        if self.sender() is self._search_task:
            self._search_task = None

    # -- rendering ---------------------------------------------------------
    def _render(self) -> None:
        self.table.setHorizontalHeaderLabels(
            [
                self._tr.tr("qa.col_question"),
                self._tr.tr("qa.col_category"),
                self._tr.tr("qa.col_language"),
                self._tr.tr("qa.col_difficulty"),
                self._tr.tr("qa.col_match"),
                self._tr.tr("qa.col_actions"),
            ]
        )
        self.table.clearContents()
        self.table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            score = self._scores.get(entry.id)
            title = QTableWidgetItem(entry.title)
            tooltip = " ".join(entry.content.split())
            if len(tooltip) > 300:
                tooltip = tooltip[:297].rstrip() + "…"
            extras: list[str] = []
            if entry.alternative_questions:
                extras.append(
                    self._tr.tr(
                        "qa.alternative_count",
                        count=len(entry.alternative_questions),
                    )
                )
            updated = format_datetime(entry.updated_at, self._tr.language)
            title.setToolTip(
                f"{tooltip}\n\n{' · '.join(extras)}\n{updated}"
                if tooltip
                else updated
            )
            title.setData(Qt.UserRole, entry.id)
            self.table.setItem(row, 0, title)

            self.table.setItem(
                row, 1, QTableWidgetItem(category_label(self._tr, entry.category))
            )
            self.table.setItem(
                row,
                2,
                QTableWidgetItem(
                    LANGUAGE_LABELS.get(
                        entry.language, self._tr.tr("qa.language_unspecified")
                    )
                ),
            )
            self.table.setItem(
                row, 3, QTableWidgetItem(difficulty_label(self._tr, entry.difficulty))
            )

            match = QTableWidgetItem(
                f"{score * 100:.0f}%" if score is not None and score > 0 else "—"
            )
            match.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 4, match)

            actions = QWidget()
            action_layout = QHBoxLayout(actions)
            action_layout.setContentsMargins(2, 0, 2, 0)
            action_layout.setSpacing(0)
            preview = icon_button(
                "eye", self._tr.tr("qa.preview_tooltip"), COLORS["FAINT"], 16
            )
            preview.clicked.connect(
                lambda _checked=False, item=entry, value=score: self._open_preview(
                    item, value
                )
            )
            edit = icon_button(
                "edit", self._tr.tr("knowledge.edit_tooltip"), COLORS["FAINT"], 16
            )
            edit.clicked.connect(
                lambda _checked=False, item=entry: self._open_editor(item)
            )
            delete = icon_button(
                "trash", self._tr.tr("qa.remove_tooltip"), COLORS["FAINT"], 16
            )
            delete.clicked.connect(
                lambda _checked=False, item=entry: self._confirm_delete(item)
            )
            action_layout.addWidget(preview)
            action_layout.addWidget(edit)
            action_layout.addWidget(delete)
            self.table.setCellWidget(row, 5, actions)

        pristine = (
            self._total == 0
            and not self._query
            and not self._category
            and not self._language
            and not self._difficulty
        )
        self.stack.setCurrentWidget(self.empty_state if pristine else self.table_card)
        has_rows = bool(self._entries)
        self.table.setVisible(has_rows)
        self.empty_label.setVisible(not has_rows)
        self.empty_label.setText(
            self._tr.tr("qa.empty_search" if self._query else "qa.empty_filter")
        )

    def _on_item_double_clicked(self, item) -> None:
        row = item.row()
        if 0 <= row < len(self._entries):
            entry = self._entries[row]
            self._open_preview(entry, self._scores.get(entry.id))

    # -- actions -----------------------------------------------------------
    def _start_practice(self) -> None:
        if self._busy:
            return
        questions = self.services.knowledge.list_questions()
        if not questions:
            self.notify.emit(self._tr.tr("practice.no_questions"), "warning")
            return
        dialog = PracticeDialog(self.window(), self._tr, questions)
        dialog.exec()

    def _add_answer(self) -> None:
        self._open_editor(None)

    def _open_editor(self, entry: KnowledgeEntry | None) -> None:
        if self._busy:
            return
        dialog = QADialog(
            self.window(),
            self._tr,
            self.services.knowledge,
            entry=entry,
            default_language=self._tr.language,
        )
        if dialog.exec() != QDialog.Accepted:
            return
        self.reload()
        self.notify.emit(
            self._tr.tr("qa.updated" if entry else "qa.saved"), "success"
        )

    def _open_preview(self, entry: KnowledgeEntry, score: float | None = None) -> None:
        dialog = QAPreviewDialog(self.window(), self._tr, entry, score)
        dialog.exec()
        if dialog.action == "edit":
            self._open_editor(entry)
        elif dialog.action == "delete":
            self._confirm_delete(entry)

    def _confirm_delete(self, entry: KnowledgeEntry) -> None:
        if self._busy:
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("qa.delete_title"),
            self._tr.tr("qa.delete_body", question=entry.title),
            self._tr.tr("dialog.delete"),
            self._tr.tr("dialog.cancel"),
        ):
            return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.knowledge.delete_entry, entry.id
        )
        self._delete_task = handle
        handle.succeeded.connect(self._on_delete_done)
        handle.failed.connect(self._on_delete_failed)
        handle.finished.connect(self._on_delete_finished)

    def _on_delete_done(self, deleted) -> None:
        if self.sender() is not self._delete_task:
            return
        if deleted:
            self.notify.emit(self._tr.tr("qa.deleted"), "success")

    def _on_delete_failed(self, message: str) -> None:
        if self.sender() is not self._delete_task:
            return
        self.notify.emit(message, "error")

    def _on_delete_finished(self) -> None:
        if self.sender() is not self._delete_task:
            return
        self._delete_task = None
        self._set_busy(False)
        self.reload()

    # -- import / export ---------------------------------------------------
    def _import_answers(self) -> None:
        if self._busy:
            return
        path, _ = QFileDialog.getOpenFileName(
            self.window(),
            self._tr.tr("qa.import"),
            "",
            "Q&A files (*.json *.csv)",
        )
        if not path:
            return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.memory.import_file, Path(path)
        )
        self._import_task = handle
        handle.succeeded.connect(self._on_import_done)
        handle.failed.connect(self._on_import_failed)
        handle.finished.connect(self._on_import_finished)

    def _on_import_done(self, result: ImportResult) -> None:
        if self.sender() is not self._import_task:
            return
        self.notify.emit(
            self._tr.tr(
                "qa.import_done", created=result.created, skipped=result.skipped
            ),
            "success" if result.created else "warning",
        )

    def _on_import_failed(self, message: str) -> None:
        if self.sender() is not self._import_task:
            return
        self.notify.emit(message, "error")

    def _on_import_finished(self) -> None:
        if self.sender() is not self._import_task:
            return
        self._import_task = None
        self._set_busy(False)
        self.reload()

    def _export_answers(self) -> None:
        if self._busy:
            return
        if self._total == 0:
            self.notify.emit(self._tr.tr("qa.export_empty"), "warning")
            return
        path, _ = QFileDialog.getSaveFileName(
            self.window(),
            self._tr.tr("qa.export"),
            "qa_memory.json",
            "JSON (*.json);;CSV (*.csv)",
        )
        if not path:
            return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.memory.export_file, Path(path)
        )
        self._export_task = handle
        handle.succeeded.connect(self._on_export_done)
        handle.failed.connect(self._on_export_failed)
        handle.finished.connect(self._on_export_finished)

    def _on_export_done(self, count: int) -> None:
        if self.sender() is not self._export_task:
            return
        self.notify.emit(self._tr.tr("qa.export_done", count=count), "success")

    def _on_export_failed(self, message: str) -> None:
        if self.sender() is not self._export_task:
            return
        self.notify.emit(message, "error")

    def _on_export_finished(self) -> None:
        if self.sender() is not self._export_task:
            return
        self._export_task = None
        self._set_busy(False)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.busy_bar.setVisible(busy)
        for widget in (
            self.add_button,
            self.practice_button,
            self.import_button,
            self.export_button,
            self.search_edit,
            self.category_filter,
            self.language_filter,
            self.difficulty_filter,
            self.table,
        ):
            widget.setEnabled(not busy)
        self.empty_add_button.setEnabled(not busy)

    # -- lifecycle ---------------------------------------------------------
    def focus_search(self) -> None:
        self.search_edit.setFocus(Qt.ShortcutFocusReason)
        self.search_edit.selectAll()

    def on_shown(self) -> None:
        self.reload()

    def retranslate(self) -> None:
        self.header.retranslate()
        self.add_button.setText(self._tr.tr("qa.add"))
        self.empty_add_button.setText(self._tr.tr("qa.add"))
        self.practice_button.setText(self._tr.tr("qa.practice"))
        self.import_button.setToolTip(self._tr.tr("qa.import"))
        self.export_button.setToolTip(self._tr.tr("qa.export"))
        self.search_edit.setPlaceholderText(self._tr.tr("qa.search_placeholder"))
        self.empty_title.setText(self._tr.tr("qa.empty_title"))
        self.empty_body.setText(self._tr.tr("qa.empty_body"))
        self.hint.setText(self._tr.tr("qa.hint"))
        self._sync_filters()
        self._update_stats()
        self._render()

    def _sync_filters(self) -> None:
        blocker = QSignalBlocker(self.category_filter)
        self.category_filter.setItemText(0, self._tr.tr("qa.all_categories"))
        for index in range(1, self.category_filter.count()):
            slug = str(self.category_filter.itemData(index) or "")
            self.category_filter.setItemText(index, category_label(self._tr, slug))
        del blocker

        blocker = QSignalBlocker(self.language_filter)
        self.language_filter.setItemText(0, self._tr.tr("qa.all_languages"))
        for index in range(1, self.language_filter.count()):
            code = str(self.language_filter.itemData(index) or "")
            self.language_filter.setItemText(index, LANGUAGE_LABELS.get(code, code))
        del blocker

        blocker = QSignalBlocker(self.difficulty_filter)
        self.difficulty_filter.setItemText(0, self._tr.tr("qa.all_difficulties"))
        for index in range(1, self.difficulty_filter.count()):
            slug = str(self.difficulty_filter.itemData(index) or "")
            self.difficulty_filter.setItemText(index, difficulty_label(self._tr, slug))
        del blocker
