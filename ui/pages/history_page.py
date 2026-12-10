"""Session history page."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from models.entities import Session
from services.container import ServiceContainer
from ui import icons
from ui.base import BasePage, PageHeader, icon_button
from ui.dialogs.confirm import ConfirmDialog
from ui.theme import COLORS
from ui.utils import format_datetime, format_time


class HistoryPage(BasePage):
    open_session = Signal(str)
    session_deleted = Signal(str)

    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._sessions: list[Session] = []
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(260)
        self._search_timer.timeout.connect(self.reload)

        self._build_ui()
        self.reload()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)

        self.header = PageHeader(self._tr, "history.title", "history.subtitle")
        self.refresh_button = icon_button("refresh", "", COLORS["MUTED"], 17)
        self.refresh_button.clicked.connect(self.reload)
        self.header.add_action(self.refresh_button)
        layout.addWidget(self.header)

        search_row = QHBoxLayout()
        search_row.setSpacing(10)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.addAction(icons.icon("search", COLORS["FAINT"], 16), QLineEdit.LeadingPosition)
        self.search.textChanged.connect(lambda _text: self._search_timer.start())
        search_row.addWidget(self.search, 1)
        layout.addLayout(search_row)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(10, 8, 10, 8)
        card_layout.setSpacing(0)

        self.table = QTableWidget(0, 4)
        self.table.setShowGrid(False)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(48)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setFocusPolicy(Qt.NoFocus)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.Fixed)
        self.table.setColumnWidth(3, 118)
        self.table.cellDoubleClicked.connect(self._on_double_click)
        card_layout.addWidget(self.table)

        self.empty_label = QLabel()
        self.empty_label.setObjectName("EmptyBody")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.empty_label.setWordWrap(True)
        self.empty_label.setContentsMargins(20, 40, 20, 40)
        card_layout.addWidget(self.empty_label)
        layout.addWidget(card, 1)

    # -- data --------------------------------------------------------------
    def reload(self) -> None:
        search = self.search.text().strip() if hasattr(self, "search") else ""
        try:
            self._sessions = self.services.copilot.list_sessions(search)
        except Exception:  # noqa: BLE001
            self._sessions = []
        self._populate_table(search)

    def _populate_table(self, search: str = "") -> None:
        self.table.setHorizontalHeaderLabels(
            [
                self._tr.tr("history.col_title"),
                self._tr.tr("history.col_updated"),
                self._tr.tr("history.col_messages"),
                self._tr.tr("history.col_actions"),
            ]
        )
        self.table.setRowCount(len(self._sessions))
        for row, session in enumerate(self._sessions):
            title = session.title.strip() or self._tr.tr("history.untitled")
            title_item = QTableWidgetItem(title)
            title_item.setToolTip(title)
            self.table.setItem(row, 0, title_item)

            updated = QTableWidgetItem(format_datetime(session.updated_at, self._tr.language))
            updated.setToolTip(format_time(session.updated_at))
            self.table.setItem(row, 1, updated)

            count = QTableWidgetItem(self._tr.tr("history.messages", count=session.messages_count))
            count.setTextAlignment(Qt.AlignCenter)
            self.table.setItem(row, 2, count)

            actions = QWidget()
            action_layout = QHBoxLayout(actions)
            action_layout.setContentsMargins(2, 0, 2, 0)
            action_layout.setSpacing(4)
            open_button = QPushButton()
            open_button.setObjectName("Chip")
            open_button.setProperty("compact", "true")
            open_button.setText(self._tr.tr("history.open"))
            open_button.setCursor(Qt.PointingHandCursor)
            open_button.clicked.connect(
                lambda _checked=False, sid=session.id: self.open_session.emit(sid)
            )
            action_layout.addWidget(open_button)
            delete = icon_button(
                "trash", self._tr.tr("history.delete_tooltip"), COLORS["FAINT"], 16
            )
            delete.clicked.connect(
                lambda _checked=False, sid=session.id: self._confirm_delete(sid)
            )
            action_layout.addWidget(delete)
            self.table.setCellWidget(row, 3, actions)

        has_sessions = bool(self._sessions)
        self.table.setVisible(has_sessions)
        self.empty_label.setVisible(not has_sessions)
        if has_sessions:
            self.empty_label.setText("")
        elif search:
            self.empty_label.setText(self._tr.tr("history.empty_search"))
        else:
            self.empty_label.setText(self._tr.tr("history.empty"))

    def _on_double_click(self, row: int, _column: int) -> None:
        if 0 <= row < len(self._sessions):
            self.open_session.emit(self._sessions[row].id)

    def _confirm_delete(self, session_id: str) -> None:
        session = next((s for s in self._sessions if s.id == session_id), None)
        if session is None:
            return
        title = session.title.strip() or self._tr.tr("history.untitled")
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("history.delete_title"),
            self._tr.tr("history.delete_body", title=title),
            self._tr.tr("dialog.delete"),
            self._tr.tr("dialog.cancel"),
        ):
            return
        try:
            self.services.copilot.delete_session(session_id)
        except Exception as exc:  # noqa: BLE001
            self.notify.emit(str(exc), "error")
            return
        self.session_deleted.emit(session_id)
        self.reload()

    # -- lifecycle ---------------------------------------------------------
    def on_shown(self) -> None:
        self.reload()

    def retranslate(self) -> None:
        self.header.retranslate()
        self.refresh_button.setToolTip(self._tr.tr("common.refresh"))
        self.search.setPlaceholderText(self._tr.tr("history.search_placeholder"))
        self._populate_table(self.search.text().strip())
