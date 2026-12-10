"""Dashboard: readiness, KPI cards, setup checklist and recent sessions."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from services.container import ServiceContainer
from ui import icons
from ui.base import (
    BasePage,
    PageHeader,
    StatusPill,
    icon_button,
    primary_button,
    secondary_button,
)
from ui.theme import COLORS
from ui.utils import format_datetime
from ui.widgets.cards import Meter, ResponsiveCardGrid, SectionCard, StatCard


class _ChecklistRow(QFrame):
    clicked = Signal()

    def __init__(self, icon_name: str, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("ChecklistRow")
        self.setCursor(Qt.PointingHandCursor)
        self._done = False
        layout = QHBoxLayout(self)
        layout.setContentsMargins(2, 7, 2, 7)
        layout.setSpacing(10)
        self.state_icon = QLabel()
        self.state_icon.setFixedSize(20, 20)
        layout.addWidget(self.state_icon, 0, Qt.AlignVCenter)
        self.icon_label = QLabel()
        self.icon_label.setPixmap(icons.pixmap(icon_name, COLORS["MUTED"], 15))
        layout.addWidget(self.icon_label, 0, Qt.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        self.title_label = QLabel()
        self.title_label.setObjectName("ChecklistTitle")
        self.hint_label = QLabel()
        self.hint_label.setObjectName("Hint")
        texts.addWidget(self.title_label)
        texts.addWidget(self.hint_label)
        layout.addLayout(texts, 1)
        self.pill = StatusPill()
        layout.addWidget(self.pill, 0, Qt.AlignVCenter)
        self.arrow = QLabel()
        self.arrow.setPixmap(icons.pixmap("chevron", COLORS["FAINT"], 14))
        layout.addWidget(self.arrow, 0, Qt.AlignVCenter)

    def set_done(self, done: bool) -> None:
        self._done = done
        color = COLORS["SUCCESS"] if done else COLORS["FAINT"]
        name = "check" if done else "circle"
        self.state_icon.setPixmap(icons.pixmap(name, color, 18))
        self.arrow.setVisible(not done)

    def set_texts(self, title: str, hint: str, done_text: str, todo_text: str) -> None:
        self.title_label.setText(title)
        self.hint_label.setText(hint)
        self.pill.set_kind(
            "ok" if self._done else "",
            done_text if self._done else todo_text,
        )

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class DashboardPage(BasePage):
    navigate_requested = Signal(str)
    open_session = Signal(str)
    start_session = Signal()
    shortcuts_requested = Signal()

    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._checklist_rows: dict[str, _ChecklistRow] = {}
        self._session_rows: list[QWidget] = []
        self._build_ui()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 16)
        layout.setSpacing(12)

        self.header = PageHeader(self._tr, "dashboard.title", "dashboard.subtitle")
        self.shortcut_button = icon_button(
            "keyboard", self._tr.tr("shortcuts.open"), COLORS["MUTED"], 17
        )
        self.shortcut_button.clicked.connect(self.shortcuts_requested.emit)
        self.header.add_action(self.shortcut_button)
        self.start_button = primary_button("", "play")
        self.start_button.clicked.connect(self.start_session.emit)
        self.header.add_action(self.start_button)
        layout.addWidget(self.header)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setObjectName("Transparent")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 2, 8, 8)
        body.setSpacing(14)

        body.addWidget(self._build_hero())

        self.stats = ResponsiveCardGrid()
        self.profile_stat = StatCard("user", COLORS["ACCENT_HOVER"])
        self.profile_stat.clicked.connect(lambda: self.navigate_requested.emit("profile"))
        self.docs_stat = StatCard("book", COLORS["CYAN"])
        self.docs_stat.clicked.connect(lambda: self.navigate_requested.emit("knowledge"))
        self.qa_stat = StatCard("layers", COLORS["SUCCESS"])
        self.qa_stat.clicked.connect(lambda: self.navigate_requested.emit("qa"))
        self.api_stat = StatCard("bolt", COLORS["WARNING"])
        self.api_stat.clicked.connect(lambda: self.navigate_requested.emit("settings"))
        self.stats.set_cards(
            [self.profile_stat, self.docs_stat, self.qa_stat, self.api_stat]
        )
        body.addWidget(self.stats)

        lower = QHBoxLayout()
        lower.setSpacing(14)
        self.checklist_card = SectionCard()
        self.checklist_card.setMinimumWidth(360)
        self._build_checklist()
        lower.addWidget(self.checklist_card, 5)

        self.sessions_card = SectionCard()
        self.sessions_card.setMinimumWidth(330)
        self.view_history_button = icon_button(
            "arrow-right", self._tr.tr("dashboard.view_all"), COLORS["MUTED"], 16
        )
        self.view_history_button.clicked.connect(
            lambda: self.navigate_requested.emit("history")
        )
        self.sessions_card.add_action(self.view_history_button)
        self.sessions_body = QVBoxLayout()
        self.sessions_body.setSpacing(4)
        self.sessions_card.body.addLayout(self.sessions_body)
        self.sessions_card.body.addStretch(1)
        lower.addWidget(self.sessions_card, 4)
        body.addLayout(lower)
        body.addStretch(1)

        scroll.setWidget(content)
        layout.addWidget(scroll, 1)

    def _build_hero(self) -> QWidget:
        hero = QFrame()
        hero.setObjectName("HeroCard")
        layout = QHBoxLayout(hero)
        layout.setContentsMargins(26, 22, 26, 22)
        layout.setSpacing(24)

        texts = QVBoxLayout()
        texts.setSpacing(6)
        self.hero_eyebrow = QLabel()
        self.hero_eyebrow.setObjectName("HeroEyebrow")
        texts.addWidget(self.hero_eyebrow)
        self.hero_title = QLabel()
        self.hero_title.setObjectName("HeroTitle")
        self.hero_title.setWordWrap(True)
        texts.addWidget(self.hero_title)
        self.hero_body = QLabel()
        self.hero_body.setObjectName("HeroBody")
        self.hero_body.setWordWrap(True)
        self.hero_body.setMaximumWidth(540)
        texts.addWidget(self.hero_body)
        texts.addSpacing(6)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        self.hero_start = primary_button("", "mic")
        self.hero_start.clicked.connect(self.start_session.emit)
        buttons.addWidget(self.hero_start)
        self.hero_profile = secondary_button("", "user")
        self.hero_profile.clicked.connect(lambda: self.navigate_requested.emit("profile"))
        buttons.addWidget(self.hero_profile)
        buttons.addStretch(1)
        texts.addLayout(buttons)
        layout.addLayout(texts, 1)

        meter_block = QWidget()
        meter_block.setMinimumWidth(210)
        meter_block.setMaximumWidth(250)
        meter_layout = QVBoxLayout(meter_block)
        meter_layout.setContentsMargins(0, 4, 0, 4)
        meter_layout.setSpacing(5)
        meter_layout.setAlignment(Qt.AlignVCenter)
        self.hero_percent = QLabel("0%")
        self.hero_percent.setObjectName("HeroPercent")
        self.hero_percent.setAlignment(Qt.AlignRight)
        meter_layout.addWidget(self.hero_percent)
        self.hero_meter = Meter()
        meter_layout.addWidget(self.hero_meter)
        self.hero_meter_label = QLabel()
        self.hero_meter_label.setObjectName("HeroMeterLabel")
        self.hero_meter_label.setWordWrap(True)
        self.hero_meter_label.setAlignment(Qt.AlignRight)
        meter_layout.addWidget(self.hero_meter_label)
        layout.addWidget(meter_block, 0, Qt.AlignVCenter)
        return hero

    def _build_checklist(self) -> None:
        specs = (
            ("api", "bolt"),
            ("cv", "upload"),
            ("profile", "user"),
            ("qa", "layers"),
        )
        for key, icon_name in specs:
            row = _ChecklistRow(icon_name)
            if key == "api":
                row.clicked.connect(lambda: self.navigate_requested.emit("settings"))
            elif key in {"cv", "profile"}:
                row.clicked.connect(lambda: self.navigate_requested.emit("profile"))
            else:
                row.clicked.connect(lambda: self.navigate_requested.emit("qa"))
            self._checklist_rows[key] = row
            self.checklist_card.add_widget(row)

    # -- data --------------------------------------------------------------
    def reload(self) -> None:
        profile = self.services.profile
        completion = profile.completion()
        missing = len(profile.missing_fields())
        self.hero_percent.setText(f"{completion}%")
        self.hero_meter.set_value(completion)
        self.hero_meter_label.setText(
            self._tr.tr(
                "dashboard.completion_caption_done"
                if missing == 0
                else "dashboard.completion_caption",
                missing=missing,
            )
        )
        self.profile_stat.set_texts(
            self._tr.tr("dashboard.stat_profile"),
            self._tr.tr("dashboard.stat_profile_hint", missing=missing),
        )
        if completion == 100:
            self.profile_stat.set_value("100%")
        else:
            self.profile_stat.animate_value(completion, suffix="%")

        try:
            documents, chunks = self.services.knowledge.stats()
        except Exception:  # noqa: BLE001 - dashboard is best-effort
            documents, chunks = 0, 0
        self.docs_stat.set_texts(
            self._tr.tr("dashboard.stat_documents"),
            self._tr.tr("dashboard.stat_documents_hint", chunks=chunks),
        )
        self.docs_stat.animate_value(documents)

        questions = len(self.services.knowledge.list_questions())
        self.qa_stat.set_texts(
            self._tr.tr("dashboard.stat_questions"),
            self._tr.tr("dashboard.stat_questions_hint"),
        )
        self.qa_stat.animate_value(questions)

        ai_ready = self.services.app_settings.ai_ready
        self.api_stat.set_texts(
            self._tr.tr("dashboard.stat_api"),
            self._tr.tr("dashboard.stat_api_hint"),
        )
        self.api_stat.set_value(
            self._tr.tr(
                "dashboard.api_connected" if ai_ready else "dashboard.api_missing"
            )
        )

        done_api = ai_ready
        done_cv = profile.has_cv()
        done_profile = completion >= 70
        done_qa = questions > 0
        self._set_checklist("api", done_api, "dashboard.check_api", "dashboard.check_api_hint")
        self._set_checklist("cv", done_cv, "dashboard.check_cv", "dashboard.check_cv_hint")
        self._set_checklist(
            "profile",
            done_profile,
            "dashboard.check_profile",
            "dashboard.check_profile_hint",
            hint_values={"percent": completion},
        )
        self._set_checklist("qa", done_qa, "dashboard.check_qa", "dashboard.check_qa_hint")

        self._load_sessions()

    def _set_checklist(
        self,
        key: str,
        done: bool,
        title_key: str,
        hint_key: str,
        hint_values: dict | None = None,
    ) -> None:
        row = self._checklist_rows[key]
        row.set_done(done)
        hint = self._tr.tr(hint_key, **(hint_values or {}))
        row.set_texts(
            self._tr.tr(title_key),
            hint,
            self._tr.tr("dashboard.done"),
            self._tr.tr("dashboard.todo"),
        )

    def _load_sessions(self) -> None:
        for row in self._session_rows:
            row.setParent(None)
            row.deleteLater()
        self._session_rows.clear()
        try:
            sessions = self.services.copilot.list_sessions("")[:4]
        except Exception:  # noqa: BLE001 - best-effort
            sessions = []
        if not sessions:
            empty = QLabel(self._tr.tr("dashboard.no_sessions"))
            empty.setObjectName("EmptyBody")
            empty.setWordWrap(True)
            empty.setContentsMargins(2, 10, 2, 10)
            self.sessions_body.addWidget(empty)
            self._session_rows.append(empty)
            return
        for session in sessions:
            row = QFrame()
            row.setObjectName("SessionRow")
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(10, 8, 6, 8)
            row_layout.setSpacing(10)
            dot = QLabel()
            dot.setPixmap(icons.pixmap("chat", COLORS["ACCENT_HOVER"], 16))
            row_layout.addWidget(dot, 0, Qt.AlignVCenter)
            texts = QVBoxLayout()
            texts.setSpacing(1)
            title = QLabel(session.title or self._tr.tr("copilot.untitled"))
            title.setObjectName("SessionTitle")
            title.setTextFormat(Qt.PlainText)
            detail_parts = [
                part
                for part in (session.company, session.role_title)
                if part.strip()
            ]
            detail = " · ".join(detail_parts)
            if session.updated_at:
                stamp = format_datetime(session.updated_at, self._tr.language)
                detail = f"{detail} · {stamp}" if detail else stamp
            detail_label = QLabel(detail or self._tr.tr("dashboard.session_messages", count=session.messages_count))
            detail_label.setObjectName("Hint")
            detail_label.setTextFormat(Qt.PlainText)
            texts.addWidget(title)
            texts.addWidget(detail_label)
            row_layout.addLayout(texts, 1)
            open_button = icon_button(
                "arrow-right", self._tr.tr("dashboard.open_session"), COLORS["MUTED"], 15
            )
            open_button.clicked.connect(
                lambda _checked=False, sid=session.id: self.open_session.emit(sid)
            )
            row_layout.addWidget(open_button, 0, Qt.AlignVCenter)
            self.sessions_body.addWidget(row)
            self._session_rows.append(row)

    # -- lifecycle ---------------------------------------------------------
    def on_shown(self) -> None:
        self.reload()

    def retranslate(self) -> None:
        self.header.retranslate()
        self.start_button.setText(self._tr.tr("copilot.new_session"))
        self.shortcut_button.setToolTip(self._tr.tr("shortcuts.open"))
        self.hero_eyebrow.setText(self._tr.tr("dashboard.hero_eyebrow"))
        self.hero_title.setText(self._tr.tr("dashboard.hero_title"))
        self.hero_body.setText(self._tr.tr("dashboard.hero_body"))
        self.hero_start.setText(self._tr.tr("dashboard.start_live"))
        self.hero_profile.setText(self._tr.tr("dashboard.complete_profile"))
        self.checklist_card.set_title(self._tr.tr("dashboard.checklist_title"))
        self.checklist_card.set_subtitle(self._tr.tr("dashboard.checklist_subtitle"))
        self.sessions_card.set_title(self._tr.tr("dashboard.sessions_title"))
        self.sessions_card.set_subtitle(self._tr.tr("dashboard.sessions_subtitle"))
        self.view_history_button.setToolTip(self._tr.tr("dashboard.view_all"))
        self.reload()
