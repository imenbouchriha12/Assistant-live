"""Knowledge base management: structured entries, semantic search and imports."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal
from PySide6.QtGui import QBrush, QColor, QDragEnterEvent, QDropEvent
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
    QMenu,
    QProgressBar,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from config.constants import KNOWLEDGE_CATEGORIES
from models.entities import KnowledgeEntry
from services.container import ServiceContainer
from ui import icons
from ui.base import BasePage, PageHeader, StatusPill, icon_button, primary_button
from ui.dialogs.confirm import ConfirmDialog
from ui.dialogs.knowledge import (
    EntryEditorDialog,
    EntryPreviewDialog,
    UrlImportDialog,
    category_label,
    source_display,
)
from ui.theme import COLORS
from ui.utils import format_datetime
from ui.widgets.cards import SegmentedControl
from ui.widgets.drop_zone import DropZone

_SCOPE_CATEGORIES = {
    "projects": {"professional_projects", "academic_projects", "ai_ml"},
    "experiences": {"internships", "professional_projects", "motivation"},
    "technical": {
        "technical_skills",
        "software_engineering",
        "technical_questions",
        "project_questions",
    },
}


class KnowledgePage(BasePage):
    documents_changed = Signal()

    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._entries: list[KnowledgeEntry] = []
        self._scores: dict[str, float] = {}
        self._documents = []
        self._query = ""
        self._category = ""
        self._scope = "all"
        self._total_entries = 0
        self._total_documents = 0
        self._busy = False
        self._search_task = None
        self._import_task = None
        self._url_task = None
        self._delete_task = None

        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(300)
        self._search_timer.timeout.connect(self._start_search)

        self.setAcceptDrops(True)
        self._build_ui()
        self.reload()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 16)
        layout.setSpacing(12)

        self.header = PageHeader(self._tr, "knowledge.title", "knowledge.subtitle")
        self.stats_pill = StatusPill()
        self.stats_pill.set_kind("accent", "")
        self.header.add_action(self.stats_pill)

        self.refresh_button = icon_button(
            "refresh", self._tr.tr("common.refresh"), COLORS["MUTED"], 16
        )
        self.refresh_button.clicked.connect(self.reload)
        self.header.add_action(self.refresh_button)

        self.add_button = primary_button("", "plus")
        self.add_menu = QMenu(self.add_button)
        self.action_files = self.add_menu.addAction(
            icons.icon("folder", COLORS["TEXT_SOFT"], 16), ""
        )
        self.action_url = self.add_menu.addAction(
            icons.icon("globe", COLORS["TEXT_SOFT"], 16), ""
        )
        self.action_manual = self.add_menu.addAction(
            icons.icon("plus", COLORS["TEXT_SOFT"], 16), ""
        )
        self.action_qa = self.add_menu.addAction(
            icons.icon("chat", COLORS["TEXT_SOFT"], 16), ""
        )
        self.action_files.triggered.connect(self._browse)
        self.action_url.triggered.connect(self._add_url)
        self.action_manual.triggered.connect(self._add_manual)
        self.action_qa.triggered.connect(self._add_qa)
        self.add_button.setMenu(self.add_menu)
        self.header.add_action(self.add_button)
        layout.addWidget(self.header)

        self.busy_bar = QProgressBar()
        self.busy_bar.setObjectName("Busy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setVisible(False)
        layout.addWidget(self.busy_bar)

        self.scope_control = SegmentedControl()
        self.scope_control.changed.connect(self._on_scope_changed)
        layout.addWidget(self.scope_control, 0, Qt.AlignLeading)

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
        self.category_filter.setMinimumWidth(210)
        self.category_filter.addItem("", "")
        for slug in KNOWLEDGE_CATEGORIES:
            self.category_filter.addItem("", slug)
        self.category_filter.currentIndexChanged.connect(self._on_category_changed)
        toolbar.addWidget(self.category_filter)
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
        card_layout.setContentsMargins(28, 24, 28, 24)
        card_layout.setSpacing(8)

        icon_label = QLabel()
        icon_label.setPixmap(icons.pixmap("book", COLORS["ACCENT_HOVER"], 34))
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

        self.drop_zone = DropZone(self._tr)
        self.drop_zone.setMinimumHeight(150)
        self.drop_zone.files_dropped.connect(self._add_files)
        self.drop_zone.browse_requested.connect(self._browse)
        card_layout.addWidget(self.drop_zone)
        card_layout.addSpacing(2)

        self.empty_hint = QLabel()
        self.empty_hint.setObjectName("Hint")
        self.empty_hint.setAlignment(Qt.AlignCenter)
        self.empty_hint.setWordWrap(True)
        card_layout.addWidget(self.empty_hint)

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
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 70)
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
        self._total_entries, chunks = self.services.knowledge.entry_stats()
        try:
            self._total_documents = len(self.services.knowledge.list_documents())
        except Exception:  # noqa: BLE001 - stats are best-effort
            self._total_documents = 0
        self.stats_pill.setText(
            self._tr.tr(
                "knowledge.entry_stats", entries=self._total_entries, chunks=chunks
            )
        )
        self.stats_pill.setVisible(self._total_entries > 0)

    def _effective_category(self) -> str:
        return self._category if self._scope == "all" else ""

    def _filter_scope(self, entries: list[KnowledgeEntry]) -> list[KnowledgeEntry]:
        categories = _SCOPE_CATEGORIES.get(self._scope)
        if categories is None:
            return entries
        return [entry for entry in entries if entry.category in categories]

    def reload(self) -> None:
        self._update_stats()
        if self.search_edit.text().strip():
            self._start_search()
        else:
            self._load_browse()

    def _load_browse(self) -> None:
        self._cancel_search()
        if self._scope == "documents":
            self._documents = self.services.knowledge.list_documents()
            self._entries = []
            self._scores = {}
            self._render()
            return
        entries = self.services.knowledge.list_entries(self._effective_category())
        self._entries = self._filter_scope(entries)
        self._scores = {}
        self._render()

    def _cancel_search(self) -> None:
        if self._search_task is not None:
            self._search_task.cancel()
            self._search_task = None

    def _start_search(self) -> None:
        query = self.search_edit.text().strip()
        if not query:
            self._load_browse()
            return
        if self._scope == "documents":
            self._load_browse()
            return
        self._cancel_search()
        self._query = query
        handle = self.services.runner.submit_blocking(
            self.services.knowledge.search_entries, query, self._effective_category(), 50
        )
        self._search_task = handle
        handle.succeeded.connect(self._on_search_done)
        handle.failed.connect(self._on_search_failed)
        handle.finished.connect(self._on_search_finished)

    def _on_search_done(self, hits) -> None:
        if self.sender() is not self._search_task:
            return
        self._entries = self._filter_scope([hit.entry for hit in hits])
        self._scores = {hit.entry.id: hit.score for hit in hits}
        self._render()

    def _on_search_failed(self, message: str) -> None:
        if self.sender() is not self._search_task:
            return
        self.notify.emit(message, "error")

    def _on_search_finished(self) -> None:
        if self.sender() is self._search_task:
            self._search_task = None

    def _on_search_text(self, text: str) -> None:
        self._query = text.strip()
        if not text.strip():
            self._search_timer.stop()
            self._load_browse()
            return
        self._search_timer.start()

    def _on_category_changed(self) -> None:
        self._category = str(self.category_filter.currentData() or "")
        if self.search_edit.text().strip():
            self._start_search()
        else:
            self._load_browse()

    def _on_scope_changed(self, scope: str) -> None:
        self._scope = scope
        is_documents = scope == "documents"
        self.category_filter.setEnabled(not is_documents and scope == "all")
        self.search_edit.setEnabled(not is_documents)
        if is_documents:
            self.search_edit.clear()
        self.reload()

    # -- rendering ---------------------------------------------------------
    def _render(self) -> None:
        if self._scope == "documents":
            self._render_documents()
            return
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Stretch)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 70)
        self.table.setColumnWidth(5, 108)
        self.table.setHorizontalHeaderLabels(
            [
                self._tr.tr("knowledge.col_title"),
                self._tr.tr("knowledge.col_category"),
                self._tr.tr("knowledge.col_tags"),
                self._tr.tr("knowledge.col_source"),
                self._tr.tr("knowledge.col_match"),
                self._tr.tr("knowledge.col_actions"),
            ]
        )
        self.table.clearContents()
        self.table.setRowCount(len(self._entries))
        for row, entry in enumerate(self._entries):
            title = QTableWidgetItem(entry.title)
            score = self._scores.get(entry.id)
            tooltip = entry.content.strip()
            if len(tooltip) > 320:
                tooltip = tooltip[:317].rstrip() + "…"
            source = source_display(self._tr, entry)
            updated = format_datetime(entry.updated_at, self._tr.language)
            title.setToolTip(
                f"{tooltip}\n\n{source} · {updated}" if tooltip else f"{source} · {updated}"
            )
            title.setData(Qt.UserRole, entry.id)
            self.table.setItem(row, 0, title)

            category = QTableWidgetItem(category_label(self._tr, entry.category))
            if entry.kind == "qa":
                category.setToolTip(self._tr.tr("knowledge.qa_tooltip"))
            self.table.setItem(row, 1, category)

            tags = QTableWidgetItem(", ".join(entry.tags) if entry.tags else "—")
            if entry.tags:
                tags.setToolTip(", ".join(entry.tags))
            self.table.setItem(row, 2, tags)

            source_item = QTableWidgetItem(source)
            source_item.setToolTip(entry.source_url or entry.source_name or source)
            self.table.setItem(row, 3, source_item)

            match = QTableWidgetItem(
                f"{score * 100:.0f}%" if score is not None else "—"
            )
            match.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 4, match)

            actions = QWidget()
            action_layout = QHBoxLayout(actions)
            action_layout.setContentsMargins(2, 0, 2, 0)
            action_layout.setSpacing(0)
            preview = icon_button(
                "eye", self._tr.tr("knowledge.preview_tooltip"), COLORS["FAINT"], 16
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
                "trash", self._tr.tr("knowledge.remove_tooltip"), COLORS["FAINT"], 16
            )
            delete.clicked.connect(
                lambda _checked=False, item=entry: self._confirm_delete(item)
            )
            action_layout.addWidget(preview)
            action_layout.addWidget(edit)
            action_layout.addWidget(delete)
            self.table.setCellWidget(row, 5, actions)

        pristine = (
            self._total_entries == 0
            and not self._query
            and not self._category
        )
        self.stack.setCurrentWidget(self.empty_state if pristine else self.table_card)
        has_rows = bool(self._entries)
        self.table.setVisible(has_rows)
        self.empty_label.setVisible(not has_rows)
        if not has_rows and self._query:
            self.empty_label.setText(self._tr.tr("knowledge.empty_search"))
        elif not has_rows and self._scope != "all":
            self.empty_label.setText(self._tr.tr("knowledge.empty_scope"))
        else:
            self.empty_label.setText(self._tr.tr("knowledge.empty_filter"))

    def _render_documents(self) -> None:
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.table.setColumnWidth(5, 108)
        self.table.setHorizontalHeaderLabels(
            [
                self._tr.tr("knowledge.col_name"),
                self._tr.tr("knowledge.col_type"),
                self._tr.tr("knowledge.col_chunks"),
                self._tr.tr("knowledge.col_status"),
                self._tr.tr("knowledge.col_added"),
                self._tr.tr("knowledge.col_actions"),
            ]
        )
        self.table.clearContents()
        self.table.setRowCount(len(self._documents))
        status_colors = {
            "indexed": COLORS["SUCCESS"],
            "failed": COLORS["DANGER"],
            "processing": COLORS["WARNING"],
            "pending": COLORS["MUTED"],
        }
        for row, document in enumerate(self._documents):
            name = QTableWidgetItem(document.filename)
            name.setData(Qt.UserRole, document.id)
            name.setToolTip(document.path or document.filename)
            self.table.setItem(row, 0, name)
            self.table.setItem(row, 1, QTableWidgetItem(document.kind.upper()))
            chunks = QTableWidgetItem(str(document.chunks))
            chunks.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 2, chunks)
            status_key = f"knowledge.status_{document.status}"
            status_text = self._tr.tr(status_key)
            if status_text == status_key:
                status_text = document.status.title()
            status = QTableWidgetItem(status_text)
            color = status_colors.get(document.status)
            if color:
                status.setForeground(QBrush(QColor(color)))
            self.table.setItem(row, 3, status)
            self.table.setItem(
                row,
                4,
                QTableWidgetItem(
                    format_datetime(document.created_at, self._tr.language)
                ),
            )
            actions = QWidget()
            action_layout = QHBoxLayout(actions)
            action_layout.setContentsMargins(2, 0, 2, 0)
            action_layout.setSpacing(0)
            delete = icon_button(
                "trash", self._tr.tr("knowledge.remove_tooltip"), COLORS["FAINT"], 16
            )
            delete.clicked.connect(
                lambda _checked=False, doc=document: self._confirm_delete_document(doc)
            )
            action_layout.addWidget(delete)
            self.table.setCellWidget(row, 5, actions)

        pristine = self._total_documents == 0
        self.stack.setCurrentWidget(self.empty_state if pristine else self.table_card)
        has_rows = bool(self._documents)
        self.table.setVisible(has_rows)
        self.empty_label.setVisible(not has_rows)
        self.empty_label.setText(self._tr.tr("knowledge.empty_documents"))

    def _on_item_double_clicked(self, item) -> None:
        row = item.row()
        if 0 <= row < len(self._entries):
            entry = self._entries[row]
            self._open_preview(entry, self._scores.get(entry.id))

    # -- actions -----------------------------------------------------------
    def _browse(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(
            self.window(),
            self._tr.tr("knowledge.add_files"),
            "",
            "Documents (*.pdf *.docx *.txt *.md)",
        )
        if files:
            self._add_files(files)

    def _add_files(self, paths: list[str]) -> None:
        if self._busy:
            return
        supported = self.services.knowledge.supported_extensions()
        valid: list[Path] = []
        rejected: list[str] = []
        for raw in paths:
            path = Path(raw)
            if path.suffix.lower() in supported:
                valid.append(path)
            else:
                rejected.append(path.name)
        if rejected:
            self.notify.emit(
                self._tr.tr("knowledge.unsupported", names=", ".join(rejected)), "warning"
            )
        if not valid:
            return

        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.knowledge.ingest_files, valid
        )
        self._import_task = handle
        handle.succeeded.connect(self._on_import_done)
        handle.failed.connect(self._on_import_failed)
        handle.finished.connect(self._on_import_finished)

    def _on_import_done(self, documents) -> None:
        if self.sender() is not self._import_task:
            return
        count = len(documents) if isinstance(documents, list) else 1
        self.notify.emit(self._tr.tr("knowledge.imported", count=count), "success")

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
        self.documents_changed.emit()

    def _add_url(self) -> None:
        if self._busy:
            return
        dialog = UrlImportDialog(self.window(), self._tr)
        if dialog.exec() != QDialog.Accepted or not dialog.url:
            return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.knowledge.import_url, dialog.url
        )
        self._url_task = handle
        handle.succeeded.connect(self._on_url_done)
        handle.failed.connect(self._on_url_failed)
        handle.finished.connect(self._on_url_finished)

    def _on_url_done(self, entries) -> None:
        if self.sender() is not self._url_task:
            return
        count = len(entries) if isinstance(entries, list) else 1
        self.notify.emit(
            self._tr.tr("knowledge.imported_entries", count=count), "success"
        )

    def _on_url_failed(self, message: str) -> None:
        if self.sender() is not self._url_task:
            return
        self.notify.emit(message, "error")

    def _on_url_finished(self) -> None:
        if self.sender() is not self._url_task:
            return
        self._url_task = None
        self._set_busy(False)
        self.reload()
        self.documents_changed.emit()

    def _add_manual(self) -> None:
        self._open_editor(None, "professional_projects")

    def _add_qa(self) -> None:
        self._open_editor(None, "technical_questions")

    def _open_editor(
        self, entry: KnowledgeEntry | None, default_category: str = "professional_projects"
    ) -> None:
        if self._busy:
            return
        dialog = EntryEditorDialog(
            self.window(),
            self._tr,
            self.services.knowledge,
            entry=entry,
            default_category=default_category,
        )
        if dialog.exec() != QDialog.Accepted:
            return
        self.reload()
        self.documents_changed.emit()
        self.notify.emit(
            self._tr.tr("knowledge.updated" if entry else "knowledge.saved"), "success"
        )

    def _open_preview(self, entry: KnowledgeEntry, score: float | None = None) -> None:
        dialog = EntryPreviewDialog(self.window(), self._tr, entry, score)
        dialog.exec()
        if dialog.action == "edit":
            self._open_editor(entry)
        elif dialog.action == "delete":
            self._confirm_delete(entry)

    def _confirm_delete_document(self, document) -> None:
        if self._busy:
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("knowledge.delete_title"),
            self._tr.tr("knowledge.delete_document_body", name=document.filename),
            self._tr.tr("dialog.delete"),
            self._tr.tr("dialog.cancel"),
        ):
            return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.knowledge.remove, document.id
        )
        self._delete_task = handle
        handle.succeeded.connect(self._on_delete_done)
        handle.failed.connect(self._on_delete_failed)
        handle.finished.connect(self._on_delete_finished)

    def _confirm_delete(self, entry: KnowledgeEntry) -> None:
        if self._busy:
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("knowledge.delete_title"),
            self._tr.tr("knowledge.delete_body", name=entry.title),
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
            self.notify.emit(self._tr.tr("knowledge.deleted"), "success")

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
        self.documents_changed.emit()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.busy_bar.setVisible(busy)
        self.add_button.setEnabled(not busy)
        self.refresh_button.setEnabled(not busy)
        self.search_edit.setEnabled(not busy and self._scope != "documents")
        self.category_filter.setEnabled(not busy and self._scope == "all")
        self.scope_control.setEnabled(not busy)
        self.drop_zone.setEnabled(not busy)
        self.table.setEnabled(not busy)

    # -- drag & drop -------------------------------------------------------
    def _dropped_files(self, event) -> list[str]:
        return [
            url.toLocalFile()
            for url in event.mimeData().urls()
            if url.isLocalFile()
            and Path(url.toLocalFile()).suffix.lower()
            in self.services.knowledge.supported_extensions()
        ]

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self._dropped_files(event):
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        paths = self._dropped_files(event)
        if paths:
            event.acceptProposedAction()
            self._add_files(paths)
        else:
            event.ignore()

    # -- lifecycle ---------------------------------------------------------
    def focus_search(self) -> None:
        self.search_edit.setFocus(Qt.ShortcutFocusReason)
        self.search_edit.selectAll()

    def on_shown(self) -> None:
        self.reload()

    def retranslate(self) -> None:
        self.header.retranslate()
        self.refresh_button.setToolTip(self._tr.tr("common.refresh"))
        self.add_button.setText(self._tr.tr("knowledge.add"))
        self.action_files.setText(self._tr.tr("knowledge.add_files_menu"))
        self.action_url.setText(self._tr.tr("knowledge.add_url"))
        self.action_manual.setText(self._tr.tr("knowledge.add_entry"))
        self.action_qa.setText(self._tr.tr("knowledge.add_qa"))
        self.scope_control.set_options(
            [
                ("all", self._tr.tr("knowledge.scope_all")),
                ("documents", self._tr.tr("knowledge.scope_documents")),
                ("projects", self._tr.tr("knowledge.scope_projects")),
                ("experiences", self._tr.tr("knowledge.scope_experiences")),
                ("technical", self._tr.tr("knowledge.scope_technical")),
            ]
        )
        self.search_edit.setPlaceholderText(self._tr.tr("knowledge.search_placeholder"))
        self.category_filter.setItemText(0, self._tr.tr("knowledge.all_categories"))
        blocker = QSignalBlocker(self.category_filter)
        current = self.category_filter.currentData()
        for index in range(1, self.category_filter.count()):
            slug = str(self.category_filter.itemData(index) or "")
            self.category_filter.setItemText(index, category_label(self._tr, slug))
        if current is not None:
            found = self.category_filter.findData(current)
            if found >= 0:
                self.category_filter.setCurrentIndex(found)
        del blocker
        self.drop_zone.retranslate()
        self.empty_title.setText(self._tr.tr("knowledge.empty_title"))
        self.empty_body.setText(self._tr.tr("knowledge.empty_body"))
        self.empty_hint.setText(self._tr.tr("knowledge.empty_hint"))
        self.hint.setText(self._tr.tr("knowledge.semantic_hint"))
        self.search_edit.setEnabled(self._scope != "documents")
        self.category_filter.setEnabled(self._scope == "all")
        self._update_stats()
        self._render()
