"""Final-year project workspace: subjects, required tools and AI analysis."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from services.container import ServiceContainer
from services.pfe_service import PfeProject
from ui import icons
from ui.base import BasePage, PageHeader, StatusPill, icon_button, primary_button
from ui.dialogs.confirm import ConfirmDialog
from ui.dialogs.pfe import PfeDetailDialog, PfeEditorDialog
from ui.theme import COLORS
from ui.utils import format_datetime

_EMPTY_BODY_WIDTH = 560


class PfePage(BasePage):
    projects_changed = Signal()

    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._projects: list[PfeProject] = []
        self._busy = False
        self._analysis_task = None
        self._delete_task = None

        self._build_ui()
        self.reload()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 16)
        layout.setSpacing(12)

        self.header = PageHeader(self._tr, "pfe.title", "pfe.subtitle")
        self.stats_pill = StatusPill()
        self.stats_pill.set_kind("accent", "")
        self.header.add_action(self.stats_pill)
        self.add_button = primary_button("", "plus")
        self.add_button.clicked.connect(self._add_project)
        self.header.add_action(self.add_button)
        layout.addWidget(self.header)

        self.busy_bar = QProgressBar()
        self.busy_bar.setObjectName("Busy")
        self.busy_bar.setRange(0, 0)
        self.busy_bar.setTextVisible(False)
        self.busy_bar.setVisible(False)
        layout.addWidget(self.busy_bar)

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
        icon_label.setPixmap(icons.pixmap("graduation", COLORS["ACCENT_HOVER"], 36))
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
        # A word-wrapped label added with an alignment flag keeps its narrow
        # sizeHint width and minimum height, which clips the text. Fix the
        # width and reserve the wrapped height explicitly in retranslate().
        self.empty_body.setFixedWidth(_EMPTY_BODY_WIDTH)
        card_layout.addWidget(self.empty_body, 0, Qt.AlignCenter)

        button_row = QHBoxLayout()
        button_row.addStretch(1)
        self.empty_add_button = primary_button("", "plus")
        self.empty_add_button.clicked.connect(self._add_project)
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

        self.table = QTableWidget(0, 5)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(52)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        self.table.itemDoubleClicked.connect(self._on_item_double_clicked)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        self.table.setColumnWidth(4, 148)
        card_layout.addWidget(self.table, 1)
        return card

    # -- data --------------------------------------------------------------
    def reload(self) -> None:
        self._projects = self.services.pfe.list_projects()
        self._render()

    def _render(self) -> None:
        self.table.setHorizontalHeaderLabels(
            [
                self._tr.tr("pfe.col_title"),
                self._tr.tr("pfe.col_tools"),
                self._tr.tr("pfe.col_company"),
                self._tr.tr("pfe.col_updated"),
                self._tr.tr("pfe.col_actions"),
            ]
        )
        self.table.clearContents()
        self.table.setRowCount(len(self._projects))
        for row, project in enumerate(self._projects):
            title = QTableWidgetItem(project.title)
            preview = " ".join(project.content.split())
            if len(preview) > 320:
                preview = preview[:317].rstrip() + "…"
            title.setToolTip(preview)
            title.setData(Qt.UserRole, project.entry_id)
            self.table.setItem(row, 0, title)

            tools = QTableWidgetItem(project.tools_text or "—")
            if project.tools:
                tools.setToolTip(project.tools_text)
            self.table.setItem(row, 1, tools)

            company_parts = [part for part in (project.company, project.year) if part]
            company = QTableWidgetItem(" · ".join(company_parts) or "—")
            self.table.setItem(row, 2, company)
            self.table.setItem(
                row,
                3,
                QTableWidgetItem(
                    format_datetime(project.updated_at, self._tr.language)
                ),
            )

            actions = QWidget()
            action_layout = QHBoxLayout(actions)
            action_layout.setContentsMargins(2, 0, 2, 0)
            action_layout.setSpacing(0)
            view = icon_button(
                "eye", self._tr.tr("pfe.preview_tooltip"), COLORS["FAINT"], 16
            )
            view.clicked.connect(
                lambda _checked=False, item=project: self._open_detail(item)
            )
            analyze = icon_button(
                "sparkles", self._tr.tr("pfe.analyze_tooltip"), COLORS["FAINT"], 16
            )
            analyze.clicked.connect(
                lambda _checked=False, item=project: self._analyze(item)
            )
            edit = icon_button(
                "edit", self._tr.tr("pfe.edit_tooltip"), COLORS["FAINT"], 16
            )
            edit.clicked.connect(
                lambda _checked=False, item=project: self._open_editor(item)
            )
            delete = icon_button(
                "trash", self._tr.tr("pfe.delete_tooltip"), COLORS["FAINT"], 16
            )
            delete.clicked.connect(
                lambda _checked=False, item=project: self._confirm_delete(item)
            )
            action_layout.addWidget(view)
            action_layout.addWidget(analyze)
            action_layout.addWidget(edit)
            action_layout.addWidget(delete)
            self.table.setCellWidget(row, 4, actions)

        self.stack.setCurrentWidget(
            self.table_card if self._projects else self.empty_state
        )
        count = len(self._projects)
        stats_key = "pfe.stats_one" if count == 1 else "pfe.stats"
        self.stats_pill.setText(self._tr.tr(stats_key, count=count))
        self.stats_pill.setVisible(bool(self._projects))

    def _on_item_double_clicked(self, item) -> None:
        row = item.row()
        if 0 <= row < len(self._projects):
            self._open_detail(self._projects[row])

    # -- actions -----------------------------------------------------------
    def _add_project(self) -> None:
        self._open_editor(None)

    def _open_editor(self, project: PfeProject | None) -> None:
        if self._busy:
            return
        dialog = PfeEditorDialog(
            self.window(), self._tr, self.services.pfe, project=project
        )
        if dialog.exec() != QDialog.Accepted:
            return
        self.reload()
        self.projects_changed.emit()
        self.notify.emit(
            self._tr.tr("pfe.updated" if project else "pfe.saved"), "success"
        )

    def _open_detail(self, project: PfeProject, start_tab: int = 0) -> None:
        dialog = PfeDetailDialog(
            self.window(), self._tr, project, start_tab=start_tab
        )
        dialog.exec()
        if dialog.action == "edit":
            self._open_editor(project)
        elif dialog.action == "analyze":
            self._analyze(project)

    def _analyze(self, project: PfeProject) -> None:
        if self._busy:
            return
        if not self.services.app_settings.ai_ready:
            self.notify.emit(self._tr.tr("pfe.ai_required"), "warning")
            return
        language = self.services.app_settings.response_language
        self._set_busy(True)
        handle = self.services.runner.submit(
            lambda: self.services.pfe.analyze_project(project.entry_id, language)
        )
        self._analysis_task = handle
        handle.succeeded.connect(self._on_analysis_done)
        handle.failed.connect(self._on_analysis_failed)
        handle.finished.connect(self._on_analysis_finished)

    def _on_analysis_done(self, project: PfeProject) -> None:
        if self.sender() is not self._analysis_task:
            return
        self.reload()
        self.notify.emit(self._tr.tr("pfe.analysis_ready"), "success")
        self._open_detail(project, start_tab=1)

    def _on_analysis_failed(self, message: str) -> None:
        if self.sender() is not self._analysis_task:
            return
        self.notify.emit(
            self._tr.tr("pfe.analysis_failed", error=message), "error"
        )

    def _on_analysis_finished(self) -> None:
        if self.sender() is not self._analysis_task:
            return
        self._analysis_task = None
        self._set_busy(False)

    def _confirm_delete(self, project: PfeProject) -> None:
        if self._busy:
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("pfe.delete_title"),
            self._tr.tr("pfe.delete_body", title=project.title),
            self._tr.tr("dialog.delete"),
            self._tr.tr("dialog.cancel"),
        ):
            return
        self._set_busy(True)
        handle = self.services.runner.submit_blocking(
            self.services.pfe.delete_project, project.entry_id
        )
        self._delete_task = handle
        handle.succeeded.connect(self._on_delete_done)
        handle.failed.connect(self._on_delete_failed)
        handle.finished.connect(self._on_delete_finished)

    def _on_delete_done(self, deleted) -> None:
        if self.sender() is not self._delete_task:
            return
        if deleted:
            self.notify.emit(self._tr.tr("pfe.deleted"), "success")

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
        self.projects_changed.emit()

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.busy_bar.setVisible(busy)
        self.add_button.setEnabled(not busy)
        self.empty_add_button.setEnabled(not busy)
        self.table.setEnabled(not busy)

    # -- lifecycle ---------------------------------------------------------
    def on_shown(self) -> None:
        self.reload()

    def retranslate(self) -> None:
        self.header.retranslate()
        self.add_button.setText(self._tr.tr("pfe.add"))
        self.empty_add_button.setText(self._tr.tr("pfe.add"))
        self.empty_title.setText(self._tr.tr("pfe.empty_title"))
        self.empty_body.setText(self._tr.tr("pfe.empty_body"))
        self.empty_body.ensurePolished()
        self.empty_body.setMinimumHeight(
            self.empty_body.heightForWidth(_EMPTY_BODY_WIDTH)
        )
        self.hint.setText(self._tr.tr("pfe.hint"))
        self._render()
