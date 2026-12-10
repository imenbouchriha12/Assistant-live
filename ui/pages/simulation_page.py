"""Interview simulation: setup, live interview loop and preparation report."""

from __future__ import annotations

import html
import time
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from config.constants import LANGUAGE_LABELS
from models.entities import SimulationRun, SimulationTurn
from services.container import ServiceContainer
from services.simulation_service import (
    SIMULATION_LANGUAGES,
    SIMULATION_MODES,
    SimulationReport,
)
from transcription.audio_recorder import AudioRecorder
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
from ui.theme import COLORS
from ui.utils import format_datetime
from ui.widgets.cards import Meter, SectionCard, SegmentedControl

_MODE_ICONS = {
    "hr": "user",
    "technical": "code",
    "presentation": "star",
    "internship": "graduation",
    "pfe": "briefcase",
}
_SCORE_SPECS = (
    ("relevance", "simulation.score_relevance", COLORS["ACCENT_HOVER"]),
    ("clarity", "simulation.score_clarity", COLORS["CYAN"]),
    ("technical", "simulation.score_technical", COLORS["SUCCESS"]),
    ("communication", "simulation.score_communication", COLORS["WARNING"]),
)


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


def _bullets(items: list[str], empty: str) -> str:
    if not items:
        return empty
    return "\n".join(f"•  {item}" for item in items)


class _ScoreRow(QWidget):
    def __init__(self, tr, label_key: str, accent: str, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._label_key = label_key
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setSpacing(10)
        self.label = QLabel()
        self.label.setObjectName("SimulationScoreLabel")
        self.label.setMinimumWidth(116)
        layout.addWidget(self.label, 0)
        self.meter = Meter()
        layout.addWidget(self.meter, 1)
        self.value = QLabel("—")
        self.value.setObjectName("SimulationScoreValue")
        self.value.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.value.setFixedWidth(42)
        self.value.setStyleSheet(f"color: {accent};")
        layout.addWidget(self.value, 0)
        self.retranslate()

    def retranslate(self) -> None:
        self.label.setText(self._tr.tr(self._label_key))

    def set_value(self, value: int) -> None:
        self.value.setText(str(value))
        self.meter.set_value(value)

    def reset(self) -> None:
        self.value.setText("—")
        self.meter.set_value(0, animate=False)


class SimulationPage(BasePage):
    def __init__(self, services: ServiceContainer, tr, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = tr
        self._run: SimulationRun | None = None
        self._turns: list[SimulationTurn] = []
        self._question = ""
        self._answer_source = "keyboard"
        self._mode = "hr"
        self._evaluated_current = False
        self._question_failed = False
        self._loading_question = False
        self._submitting = False
        self._transcribing = False
        self._question_task = None
        self._answer_task = None
        self._report_task = None
        self._stt_task = None
        self._pending_audio: Path | None = None
        self._record_started = 0.0
        self._mic_status_key = "simulation.mic_ready"
        self._report: SimulationReport | None = None
        self._recent_rows: list[QWidget] = []
        self._setup_labels: list[tuple[QLabel, str]] = []
        self._setup_hints: list[tuple[QLabel, str]] = []
        self._report_titles: list[tuple[QLabel, str]] = []
        self._mode_buttons: dict[str, QPushButton] = {}
        self._score_rows: dict[str, _ScoreRow] = {}
        self._report_metrics: dict[str, tuple[QLabel, QLabel]] = {}
        self._role_initialized = False

        self._recorder = AudioRecorder(self)
        self._recorder.level_changed.connect(self._on_level)
        self._recorder.error.connect(self._on_recorder_error)
        self._record_timer = QTimer(self)
        self._record_timer.setInterval(250)
        self._record_timer.timeout.connect(self._tick_recording)

        self._build_ui()
        self.services.app_settings.api_key_changed.connect(self._on_api_key_changed)
        self.retranslate()
        self.reload_setup()

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 16)
        layout.setSpacing(12)

        self.header = PageHeader(self._tr, "simulation.title", "simulation.subtitle")
        self.profile_pill = StatusPill()
        self.profile_pill.set_kind("accent", "")
        self.header.add_action(self.profile_pill)
        layout.addWidget(self.header)

        self.stack = QStackedWidget()
        self.setup_view = self._build_setup_view()
        self.live_view = self._build_live_view()
        self.report_view = self._build_report_view()
        self.stack.addWidget(self.setup_view)
        self.stack.addWidget(self.live_view)
        self.stack.addWidget(self.report_view)
        layout.addWidget(self.stack, 1)

    def _build_setup_view(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setObjectName("Transparent")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 2, 8, 8)
        body.setSpacing(14)

        top = QHBoxLayout()
        top.setSpacing(14)

        self.mode_card = SectionCard(
            self._tr.tr("simulation.modes_title"),
            self._tr.tr("simulation.modes_subtitle"),
        )
        self.mode_card.setMinimumWidth(360)
        grid = QGridLayout()
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(8)
        self._mode_group = QButtonGroup(self)
        self._mode_group.setExclusive(True)
        for index, mode in enumerate(SIMULATION_MODES):
            button = QPushButton()
            button.setObjectName("ModeTile")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            button.setMinimumHeight(54)
            button.setIcon(icons.icon(_MODE_ICONS[mode], COLORS["MUTED"], 18))
            button.clicked.connect(
                lambda _checked=False, value=mode: self._select_mode(value)
            )
            self._mode_group.addButton(button)
            self._mode_buttons[mode] = button
            grid.addWidget(button, index // 3, index % 3)
        for column in range(3):
            grid.setColumnStretch(column, 1)
        self.mode_card.body.addLayout(grid)
        self.mode_hint = QLabel()
        self.mode_hint.setObjectName("Hint")
        self.mode_hint.setWordWrap(True)
        self.mode_card.body.addWidget(self.mode_hint)
        self.mode_card.body.addStretch(1)
        top.addWidget(self.mode_card, 5)

        self.options_card = SectionCard(
            self._tr.tr("simulation.options_title"),
            self._tr.tr("simulation.options_subtitle"),
        )
        self.options_card.setMinimumWidth(330)
        self.language_block = self._labeled(
            "simulation.language_label", self._build_language_control(),
            "simulation.language_hint",
        )
        self.options_card.body.addWidget(self.language_block)
        self.role_edit = QLineEdit()
        self.options_card.body.addWidget(
            self._labeled("simulation.role_label", self.role_edit, "simulation.role_placeholder")
        )
        self.company_edit = QLineEdit()
        self.options_card.body.addWidget(
            self._labeled(
                "simulation.company_label", self.company_edit, "simulation.company_placeholder"
            )
        )

        count_row = QWidget()
        count_layout = QHBoxLayout(count_row)
        count_layout.setContentsMargins(0, 0, 0, 0)
        count_layout.setSpacing(10)
        count_label_box = QWidget()
        count_label_layout = QVBoxLayout(count_label_box)
        count_label_layout.setContentsMargins(0, 0, 0, 0)
        count_label_layout.setSpacing(4)
        count_label = QLabel()
        count_label.setObjectName("FormLabel")
        self._setup_labels.append((count_label, "simulation.questions_label"))
        count_hint = QLabel()
        count_hint.setObjectName("Hint")
        count_hint.setWordWrap(True)
        self._setup_hints.append((count_hint, "simulation.questions_hint"))
        count_label_layout.addWidget(count_label)
        count_label_layout.addWidget(count_hint)
        count_layout.addWidget(count_label_box, 1)
        self.question_spin = QSpinBox()
        self.question_spin.setRange(4, 12)
        self.question_spin.setValue(6)
        self.question_spin.setFixedWidth(76)
        count_layout.addWidget(self.question_spin, 0, Qt.AlignTop)
        self.options_card.body.addWidget(count_row)

        self.save_checkbox = QCheckBox()
        self.save_checkbox.setChecked(True)
        self.options_card.body.addWidget(self.save_checkbox)
        self.save_hint = QLabel()
        self.save_hint.setObjectName("Hint")
        self.save_hint.setWordWrap(True)
        self.options_card.body.addWidget(self.save_hint)

        self.api_hint = QLabel()
        self.api_hint.setObjectName("FormError")
        self.api_hint.setWordWrap(True)
        self.api_hint.setVisible(False)
        self.options_card.body.addWidget(self.api_hint)

        self.start_button = primary_button("", "play")
        self.start_button.setMinimumHeight(38)
        self.start_button.clicked.connect(self._start_simulation)
        self.options_card.body.addWidget(self.start_button)
        self.readiness_label = QLabel()
        self.readiness_label.setObjectName("Hint")
        self.readiness_label.setWordWrap(True)
        self.readiness_label.setAlignment(Qt.AlignCenter)
        self.options_card.body.addWidget(self.readiness_label)

        self.consent_label = QLabel()
        self.consent_label.setObjectName("PrivacyNote")
        self.consent_label.setWordWrap(True)
        self.options_card.body.addWidget(self.consent_label)
        self.options_card.body.addStretch(1)
        top.addWidget(self.options_card, 4)
        body.addLayout(top)

        self.recent_card = SectionCard(
            self._tr.tr("simulation.recent_title"),
            self._tr.tr("simulation.recent_subtitle"),
        )
        self.recent_body = QVBoxLayout()
        self.recent_body.setSpacing(4)
        self.recent_card.body.addLayout(self.recent_body)
        self.recent_card.body.addStretch(1)
        body.addWidget(self.recent_card)
        body.addStretch(1)

        scroll.setWidget(content)
        return scroll

    def _build_language_control(self) -> QWidget:
        self.language_control = SegmentedControl()
        self.language_control.set_options(
            [(code, LANGUAGE_LABELS[code]) for code in SIMULATION_LANGUAGES]
        )
        self.language_control.set_current(
            "fr" if self._tr.language == "fr" else "en", emit=False
        )
        return self.language_control

    def _labeled(self, label_key: str, widget: QWidget, hint_key: str = "") -> QWidget:
        block = QWidget()
        layout = QVBoxLayout(block)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        label = QLabel()
        label.setObjectName("FormLabel")
        self._setup_labels.append((label, label_key))
        layout.addWidget(label)
        layout.addWidget(widget)
        if hint_key:
            hint = QLabel()
            hint.setObjectName("Hint")
            hint.setWordWrap(True)
            self._setup_hints.append((hint, hint_key))
            layout.addWidget(hint)
        return block

    def _build_live_view(self) -> QWidget:
        wrapper = QWidget()
        layout = QVBoxLayout(wrapper)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(10)
        self.progress_label = QLabel()
        self.progress_label.setObjectName("FormLabel")
        top.addWidget(self.progress_label)
        self.progress_meter = Meter()
        self.progress_meter.setFixedWidth(150)
        top.addWidget(self.progress_meter)
        top.addStretch(1)
        self.mode_pill = StatusPill()
        top.addWidget(self.mode_pill)
        self.language_pill = StatusPill()
        top.addWidget(self.language_pill)
        self.exit_button = secondary_button("", "x")
        self.exit_button.clicked.connect(self._exit_session)
        top.addWidget(self.exit_button)
        layout.addLayout(top)

        columns = QHBoxLayout()
        columns.setSpacing(14)

        self.question_card = SectionCard()
        self._build_question_card()
        columns.addWidget(self.question_card, 5)

        self.evaluation_card = SectionCard()
        self._build_evaluation_card()
        columns.addWidget(self.evaluation_card, 4)
        layout.addLayout(columns, 1)
        return wrapper

    def _build_question_card(self) -> None:
        interviewer = QWidget()
        row = QHBoxLayout(interviewer)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        avatar = QLabel()
        avatar.setPixmap(icons.pixmap("sparkles", COLORS["ACCENT_HOVER"], 20))
        avatar.setAlignment(Qt.AlignCenter)
        avatar.setFixedSize(40, 40)
        avatar.setStyleSheet(
            f"background-color: {COLORS['ACCENT_SOFT']};"
            f"border: 1px solid {COLORS['BORDER_STRONG']}; border-radius: 12px;"
        )
        row.addWidget(avatar, 0, Qt.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.interviewer_name = QLabel()
        self.interviewer_name.setObjectName("InterviewerName")
        self.interviewer_hint = QLabel()
        self.interviewer_hint.setObjectName("Hint")
        texts.addWidget(self.interviewer_name)
        texts.addWidget(self.interviewer_hint)
        row.addLayout(texts, 1)
        self.question_card.body.addWidget(interviewer)

        self.question_label = QLabel()
        self.question_label.setObjectName("SimulationQuestion")
        self.question_label.setWordWrap(True)
        self.question_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.question_label.setMinimumHeight(58)
        self.question_card.body.addWidget(self.question_label)

        self.question_busy = QProgressBar()
        self.question_busy.setObjectName("Busy")
        self.question_busy.setRange(0, 0)
        self.question_busy.setTextVisible(False)
        self.question_busy.setVisible(False)
        self.question_card.body.addWidget(self.question_busy)

        self.retry_button = secondary_button("", "refresh")
        self.retry_button.clicked.connect(self._request_question)
        self.retry_button.setVisible(False)
        self.question_card.body.addWidget(self.retry_button, 0, Qt.AlignLeft)

        self.answer_title = QLabel()
        self.answer_title.setObjectName("FormLabel")
        self.question_card.body.addWidget(self.answer_title)
        self.answer_edit = QPlainTextEdit()
        self.answer_edit.setObjectName("AnswerEdit")
        self.answer_edit.setMinimumHeight(120)
        self.answer_edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.answer_edit.textChanged.connect(self._on_answer_changed)
        self.question_card.body.addWidget(self.answer_edit, 1)
        self.answer_hint = QLabel()
        self.answer_hint.setObjectName("Hint")
        self.answer_hint.setWordWrap(True)
        self.question_card.body.addWidget(self.answer_hint)

        mic_row = QHBoxLayout()
        mic_row.setSpacing(8)
        self.record_button = secondary_button("", "mic")
        self.record_button.setObjectName("MicButton")
        self.record_button.clicked.connect(self._toggle_recording)
        mic_row.addWidget(self.record_button)
        self.record_timer_label = QLabel("00:00")
        self.record_timer_label.setObjectName("RecordTimer")
        self.record_timer_label.setVisible(False)
        mic_row.addWidget(self.record_timer_label)
        self.level_meter = Meter()
        self.level_meter.setFixedWidth(90)
        mic_row.addWidget(self.level_meter)
        self.mic_status = QLabel()
        self.mic_status.setObjectName("Hint")
        self.mic_status.setWordWrap(True)
        mic_row.addWidget(self.mic_status, 1)
        self.question_card.body.addLayout(mic_row)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self.word_count = QLabel()
        self.word_count.setObjectName("Hint")
        bottom.addWidget(self.word_count)
        bottom.addStretch(1)
        self.submit_button = primary_button("", "send")
        self.submit_button.clicked.connect(self._submit_answer)
        bottom.addWidget(self.submit_button)
        self.question_card.body.addLayout(bottom)

        shortcut = QShortcut(QKeySequence("Ctrl+Return"), self.answer_edit)
        shortcut.setContext(Qt.WidgetWithChildrenShortcut)
        shortcut.activated.connect(self._submit_answer)

    def _build_evaluation_card(self) -> None:
        self.eval_overall_label = QLabel()
        self.eval_overall_label.setObjectName("SimulationOverall")
        self.eval_overall_label.setVisible(False)
        self.evaluation_card.add_action(self.eval_overall_label)

        self.eval_stack = QStackedWidget()
        self.eval_stack.addWidget(self._build_eval_empty())
        self.eval_stack.addWidget(self._build_eval_loading())
        self.eval_stack.addWidget(self._build_eval_content())
        self.evaluation_card.add_widget(self.eval_stack, 1)

        action_row = QHBoxLayout()
        action_row.setContentsMargins(0, 4, 0, 0)
        self.saved_pill = StatusPill()
        self.saved_pill.set_kind("ok", "")
        self.saved_pill.setVisible(False)
        action_row.addWidget(self.saved_pill)
        action_row.addStretch(1)
        self.next_button = primary_button("", "arrow-right")
        self.next_button.clicked.connect(self._advance)
        self.next_button.setVisible(False)
        action_row.addWidget(self.next_button)
        self.evaluation_card.body.addLayout(action_row)

    def _build_eval_empty(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(18, 24, 18, 24)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignCenter)
        icon = QLabel()
        icon.setPixmap(icons.pixmap("star", COLORS["FAINT"], 30))
        icon.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon)
        self.eval_empty_title = QLabel()
        self.eval_empty_title.setObjectName("EmptyTitle")
        self.eval_empty_title.setAlignment(Qt.AlignCenter)
        self.eval_empty_title.setWordWrap(True)
        layout.addWidget(self.eval_empty_title)
        self.eval_empty_body = QLabel()
        self.eval_empty_body.setObjectName("EmptyBody")
        self.eval_empty_body.setAlignment(Qt.AlignCenter)
        self.eval_empty_body.setWordWrap(True)
        layout.addWidget(self.eval_empty_body)
        return widget

    def _build_eval_loading(self) -> QWidget:
        widget = QWidget()
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(18, 24, 18, 24)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignCenter)
        self.eval_loading_label = QLabel()
        self.eval_loading_label.setObjectName("Muted")
        self.eval_loading_label.setAlignment(Qt.AlignCenter)
        self.eval_loading_label.setWordWrap(True)
        layout.addWidget(self.eval_loading_label)
        bar = QProgressBar()
        bar.setObjectName("Busy")
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setFixedWidth(200)
        layout.addWidget(bar, 0, Qt.AlignCenter)
        return widget

    def _build_eval_content(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        content = QWidget()
        content.setObjectName("Transparent")
        layout = QVBoxLayout(content)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(8)

        for key, label_key, accent in _SCORE_SPECS:
            row = _ScoreRow(self._tr, label_key, accent)
            self._score_rows[key] = row
            layout.addWidget(row)

        self.feedback_title = QLabel()
        self.feedback_title.setObjectName("FormLabel")
        layout.addWidget(self.feedback_title)
        self.feedback_label = QLabel()
        self.feedback_label.setObjectName("SimulationBody")
        self.feedback_label.setWordWrap(True)
        self.feedback_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.feedback_label)

        self.strengths_title = QLabel()
        self.strengths_title.setObjectName("FormLabel")
        layout.addWidget(self.strengths_title)
        self.strengths_label = QLabel()
        self.strengths_label.setObjectName("SimulationBody")
        self.strengths_label.setWordWrap(True)
        self.strengths_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.strengths_label)

        self.missing_title = QLabel()
        self.missing_title.setObjectName("SimulationWarningTitle")
        layout.addWidget(self.missing_title)
        self.missing_label = QLabel()
        self.missing_label.setObjectName("SimulationBody")
        self.missing_label.setWordWrap(True)
        self.missing_label.setTextFormat(Qt.PlainText)
        layout.addWidget(self.missing_label)

        improved_header = QHBoxLayout()
        improved_header.setSpacing(6)
        self.improved_title = QLabel()
        self.improved_title.setObjectName("FormLabel")
        improved_header.addWidget(self.improved_title, 1)
        self.copy_button = icon_button(
            "copy", self._tr.tr("simulation.copy_improved"), COLORS["MUTED"], 15
        )
        self.copy_button.clicked.connect(self._copy_improved)
        improved_header.addWidget(self.copy_button, 0, Qt.AlignRight)
        layout.addLayout(improved_header)
        self.improved_hint = QLabel()
        self.improved_hint.setObjectName("Hint")
        self.improved_hint.setWordWrap(True)
        layout.addWidget(self.improved_hint)
        self.improved_view = QTextBrowser()
        self.improved_view.setObjectName("ImprovedAnswer")
        self.improved_view.setMinimumHeight(110)
        self.improved_view.setMaximumHeight(210)
        self.improved_view.setOpenExternalLinks(False)
        layout.addWidget(self.improved_view)
        layout.addStretch(1)
        scroll.setWidget(content)
        return scroll

    def _build_report_view(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QFrame.NoFrame)
        content = QWidget()
        content.setObjectName("Transparent")
        body = QVBoxLayout(content)
        body.setContentsMargins(0, 2, 8, 8)
        body.setSpacing(14)

        actions = QHBoxLayout()
        actions.setSpacing(8)
        self.report_copy_button = secondary_button("", "copy")
        self.report_copy_button.clicked.connect(self._copy_report)
        actions.addWidget(self.report_copy_button)
        actions.addStretch(1)
        self.report_new_button = primary_button("", "plus")
        self.report_new_button.clicked.connect(self._new_simulation)
        actions.addWidget(self.report_new_button)
        body.addLayout(actions)

        hero = QFrame()
        hero.setObjectName("HeroCard")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(26, 22, 26, 22)
        hero_layout.setSpacing(24)
        texts = QVBoxLayout()
        texts.setSpacing(5)
        self.report_eyebrow = QLabel()
        self.report_eyebrow.setObjectName("HeroEyebrow")
        texts.addWidget(self.report_eyebrow)
        self.report_hero_title = QLabel()
        self.report_hero_title.setObjectName("HeroTitle")
        self.report_hero_title.setWordWrap(True)
        texts.addWidget(self.report_hero_title)
        self.report_summary = QLabel()
        self.report_summary.setObjectName("HeroBody")
        self.report_summary.setWordWrap(True)
        self.report_summary.setMaximumWidth(650)
        self.report_summary.setTextFormat(Qt.PlainText)
        texts.addWidget(self.report_summary)
        hero_layout.addLayout(texts, 1)
        score_box = QVBoxLayout()
        score_box.setSpacing(0)
        score_box.setAlignment(Qt.AlignCenter)
        self.report_overall = QLabel("0")
        self.report_overall.setObjectName("ReportOverall")
        self.report_overall.setAlignment(Qt.AlignCenter)
        score_box.addWidget(self.report_overall)
        self.report_overall_caption = QLabel()
        self.report_overall_caption.setObjectName("HeroMeterLabel")
        self.report_overall_caption.setAlignment(Qt.AlignCenter)
        score_box.addWidget(self.report_overall_caption)
        hero_layout.addLayout(score_box, 0)
        body.addWidget(hero)

        metrics = QHBoxLayout()
        metrics.setSpacing(10)
        for key, label_key, accent in _SCORE_SPECS:
            card = QFrame()
            card.setObjectName("ReportScore")
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(14, 12, 14, 12)
            card_layout.setSpacing(2)
            title = QLabel()
            title.setObjectName("StatLabel")
            self._report_titles.append((title, label_key))
            value = QLabel("0")
            value.setObjectName("ReportScoreValue")
            value.setStyleSheet(f"color: {accent};")
            card_layout.addWidget(title)
            card_layout.addWidget(value)
            self._report_metrics[key] = (title, value)
            metrics.addWidget(card, 1)
        body.addLayout(metrics)

        columns = QHBoxLayout()
        columns.setSpacing(14)
        self.report_strengths_card = SectionCard()
        self.report_strengths = QLabel()
        self.report_strengths.setObjectName("SimulationBody")
        self.report_strengths.setWordWrap(True)
        self.report_strengths.setTextFormat(Qt.PlainText)
        self.report_strengths.setAlignment(Qt.AlignTop)
        self.report_strengths_card.body.addWidget(self.report_strengths)
        self.report_strengths_card.body.addStretch(1)
        columns.addWidget(self.report_strengths_card, 1)

        self.report_improvements_card = SectionCard()
        self.report_improvements = QLabel()
        self.report_improvements.setObjectName("SimulationBody")
        self.report_improvements.setWordWrap(True)
        self.report_improvements.setTextFormat(Qt.PlainText)
        self.report_improvements.setAlignment(Qt.AlignTop)
        self.report_improvements_card.body.addWidget(self.report_improvements)
        self.report_improvements_card.body.addStretch(1)
        columns.addWidget(self.report_improvements_card, 1)
        body.addLayout(columns)

        self.report_next_card = SectionCard()
        self.report_next_steps = QLabel()
        self.report_next_steps.setObjectName("SimulationBody")
        self.report_next_steps.setWordWrap(True)
        self.report_next_steps.setTextFormat(Qt.PlainText)
        self.report_next_card.body.addWidget(self.report_next_steps)
        body.addWidget(self.report_next_card)

        self.report_review_card = SectionCard()
        self.report_review = QTextBrowser()
        self.report_review.setObjectName("PreviewBody")
        self.report_review.setMinimumHeight(280)
        self.report_review.setOpenExternalLinks(False)
        self.report_review_card.add_widget(self.report_review, 1)
        body.addWidget(self.report_review_card)
        body.addStretch(1)

        scroll.setWidget(content)
        return scroll

    # -- setup -------------------------------------------------------------
    def _select_mode(self, mode: str) -> None:
        if mode not in self._mode_buttons:
            return
        self._mode = mode
        button = self._mode_buttons[mode]
        if not button.isChecked():
            button.setChecked(True)
        for key, item in self._mode_buttons.items():
            color = COLORS["ACCENT_HOVER"] if key == mode else COLORS["MUTED"]
            item.setIcon(icons.icon(_MODE_ICONS[key], color, 18))
        self.mode_hint.setText(self._tr.tr(f"simulation.mode_{mode}_hint"))

    def _refresh_setup(self) -> None:
        profile = self.services.profile
        completion = profile.completion()
        try:
            entries, _chunks = self.services.knowledge.entry_stats()
        except Exception:  # noqa: BLE001 - readiness is best-effort
            entries = 0
        self.profile_pill.setText(self._tr.tr("simulation.profile_pill", percent=completion))
        self.readiness_label.setText(
            self._tr.tr("simulation.readiness", percent=completion, entries=entries)
        )
        has_key = self.services.app_settings.ai_ready
        self.api_hint.setVisible(not has_key)
        self.api_hint.setText(self._tr.tr("simulation.api_required"))
        self.start_button.setEnabled(has_key)
        if not self._role_initialized:
            self._role_initialized = True
            headline = profile.verified_values().get("headline", "").strip()
            if headline and not self.role_edit.text().strip():
                self.role_edit.setText(headline)
        self._reload_recent()

    def reload_setup(self) -> None:
        self._refresh_setup()

    def _reload_recent(self) -> None:
        _clear_layout(self.recent_body)
        self._recent_rows.clear()
        try:
            runs = self.services.simulation.list_runs(8)
        except Exception:  # noqa: BLE001 - recent list is best-effort
            runs = []
        if not runs:
            empty = QLabel(self._tr.tr("simulation.recent_empty"))
            empty.setObjectName("EmptyBody")
            empty.setWordWrap(True)
            empty.setContentsMargins(2, 10, 2, 10)
            self.recent_body.addWidget(empty)
            self._recent_rows.append(empty)
            return
        for run in runs:
            self.recent_body.addWidget(self._build_recent_row(run))

    def _build_recent_row(self, run: SimulationRun) -> QWidget:
        row = QFrame()
        row.setObjectName("SessionRow")
        layout = QHBoxLayout(row)
        layout.setContentsMargins(10, 8, 6, 8)
        layout.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(icons.pixmap("sparkles", COLORS["ACCENT_HOVER"], 16))
        layout.addWidget(icon, 0, Qt.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        title = f"{self._mode_label(run.mode)}"
        target = " · ".join(part for part in (run.role_title, run.company) if part)
        if target:
            title = f"{title} — {target}"
        title_label = QLabel(title)
        title_label.setObjectName("SessionTitle")
        title_label.setTextFormat(Qt.PlainText)
        texts.addWidget(title_label)
        detail_bits = [
            self._tr.tr(
                "simulation.status_completed" if run.completed else "simulation.status_active"
            )
        ]
        if run.turn_count:
            detail_bits.append(
                self._tr.tr(
                    "simulation.run_summary",
                    turns=run.turn_count,
                    score=round(run.average_score),
                )
            )
        if run.updated_at:
            detail_bits.append(format_datetime(run.updated_at, self._tr.language))
        detail = QLabel(" · ".join(detail_bits))
        detail.setObjectName("Hint")
        detail.setTextFormat(Qt.PlainText)
        texts.addWidget(detail)
        layout.addLayout(texts, 1)
        open_button = secondary_button(
            self._tr.tr(
                "simulation.view_report" if run.completed else "simulation.continue"
            )
        )
        open_button.setMinimumHeight(28)
        open_button.clicked.connect(
            lambda _checked=False, run_id=run.id: self._open_run(run_id)
        )
        layout.addWidget(open_button, 0, Qt.AlignVCenter)
        self._recent_rows.append(row)
        return row

    def _mode_label(self, mode: str) -> str:
        return self._tr.tr(f"simulation.mode_{mode}")

    # -- run lifecycle -----------------------------------------------------
    def _start_simulation(self) -> None:
        if not self.services.app_settings.ai_ready:
            self.notify.emit(self._tr.tr("simulation.api_required"), "warning")
            return
        if self._run is not None and self._active_tasks():
            self.notify.emit(self._tr.tr("simulation.busy_wait"), "warning")
            return
        mode = self._mode
        language = self.language_control.current() or "en"
        try:
            run = self.services.simulation.create_run(
                mode=mode,
                language=language,
                role_title=self.role_edit.text().strip(),
                company=self.company_edit.text().strip(),
                question_limit=self.question_spin.value(),
            )
        except Exception as exc:  # noqa: BLE001 - user-facing service errors
            self.notify.emit(str(exc), "error")
            return
        self._adopt_run(run, [])

    def _adopt_run(self, run: SimulationRun, turns: list[SimulationTurn]) -> None:
        self._run = run
        self._turns = list(turns)
        self._question = ""
        self._answer_source = "keyboard"
        self._evaluated_current = False
        self._loading_question = False
        self._submitting = False
        self._transcribing = False
        self._report = None
        self.answer_edit.blockSignals(True)
        self.answer_edit.clear()
        self.answer_edit.blockSignals(False)
        self.level_meter.set_value(0, animate=False)
        self.record_timer_label.setVisible(False)
        self.record_timer_label.setText("00:00")
        self._select_mode(run.mode)
        self.language_control.set_current(run.language, emit=False)
        self.role_edit.setText(run.role_title)
        self.company_edit.setText(run.company)
        self.question_spin.setValue(run.question_limit)
        self.stack.setCurrentWidget(self.live_view)
        self._update_run_pills()
        self._update_progress()
        self._set_mic_status("simulation.mic_ready")
        self._update_controls()

        if run.completed:
            report = self.services.simulation.report_for(run)
            if report is not None:
                self._show_report(report)
                return
            if self._turns:
                self._generate_report()
                return
        if len(self._turns) >= run.question_limit:
            self._generate_report()
            return
        self._request_question()

    def _open_run(self, run_id: str) -> None:
        run = self.services.simulation.get_run(run_id)
        if run is None:
            self.notify.emit(self._tr.tr("simulation.run_missing"), "warning")
            self._reload_recent()
            return
        turns = self.services.simulation.list_turns(run.id)
        self._adopt_run(run, turns)

    def _new_simulation(self) -> None:
        self._run = None
        self._turns = []
        self._question = ""
        self._report = None
        self.stack.setCurrentWidget(self.setup_view)
        self._reload_recent()
        self._refresh_setup()

    def _exit_session(self) -> None:
        if self._run is None:
            self._new_simulation()
            return
        if self._report_task is not None:
            self.notify.emit(self._tr.tr("simulation.busy_wait"), "warning")
            return
        if self._turns and not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("simulation.exit_title"),
            self._tr.tr("simulation.exit_body"),
            self._tr.tr("simulation.exit"),
            self._tr.tr("dialog.cancel"),
            danger=False,
        ):
            return
        if self._recorder.is_recording:
            self._recorder.cancel()
        self._record_timer.stop()
        for attr in ("_question_task", "_answer_task"):
            task = getattr(self, attr)
            if task is not None:
                task.cancel()
                setattr(self, attr, None)
        if self._stt_task is not None:
            # Keep the handle so its finished callback still deletes the temp WAV.
            self._stt_task.cancel()
        self._transcribing = False
        if not self._turns and self._run is not None:
            try:
                self.services.simulation.delete_run(self._run.id)
            except Exception:  # noqa: BLE001 - cleanup is best-effort
                pass
        self._new_simulation()

    def _active_tasks(self) -> bool:
        return any(
            task is not None
            for task in (
                self._question_task,
                self._answer_task,
                self._report_task,
                self._stt_task,
            )
        )

    def _update_run_pills(self) -> None:
        if self._run is None:
            return
        self.mode_pill.set_kind("accent", self._mode_label(self._run.mode))
        self.language_pill.set_kind(
            "", LANGUAGE_LABELS.get(self._run.language, self._run.language.upper())
        )
        self.interviewer_name.setText("Grok")

    def _update_progress(self) -> None:
        if self._run is None:
            self.progress_label.setText("")
            self.progress_meter.set_value(0, animate=False)
            return
        total = self._run.question_limit
        current = len(self._turns) + (0 if self._evaluated_current else 1)
        current = max(1, min(current, total))
        self.progress_label.setText(
            self._tr.tr("simulation.progress", current=current, total=total)
        )
        self.progress_meter.set_value(round(100 * len(self._turns) / max(1, total)))

    # -- questions ---------------------------------------------------------
    def _request_question(self) -> None:
        if self._run is None or self._question_task is not None:
            return
        run, turns = self._run, list(self._turns)
        self._question = ""
        self._evaluated_current = False
        self._question_failed = False
        self._loading_question = True
        self.retry_button.setVisible(False)
        self.question_busy.setVisible(True)
        self.question_label.setText(self._tr.tr("simulation.question_loading"))
        self.answer_edit.blockSignals(True)
        self.answer_edit.clear()
        self.answer_edit.blockSignals(False)
        self._answer_source = "keyboard"
        self.eval_stack.setCurrentIndex(0)
        self.eval_overall_label.setVisible(False)
        self.saved_pill.setVisible(False)
        self.next_button.setVisible(False)
        self.record_timer_label.setVisible(False)
        self.level_meter.set_value(0, animate=False)
        self._set_mic_status("simulation.mic_ready")
        self._update_controls()
        handle = self.services.runner.submit(
            lambda: self.services.simulation.next_question(run, turns)
        )
        self._question_task = handle
        handle.succeeded.connect(self._on_question_ready)
        handle.failed.connect(self._on_question_failed)
        handle.finished.connect(self._on_question_finished)

    def _on_question_ready(self, question) -> None:
        if self.sender() is not self._question_task:
            return
        self._question = str(question or "").strip()
        self._loading_question = False
        self._question_failed = False
        self.question_busy.setVisible(False)
        self.question_label.setText(self._question)
        self.retry_button.setVisible(False)
        self.answer_edit.setFocus(Qt.OtherFocusReason)
        self._update_progress()
        self._update_controls()

    def _on_question_failed(self, message: str) -> None:
        if self.sender() is not self._question_task:
            return
        self._loading_question = False
        self._question_failed = True
        self.question_busy.setVisible(False)
        self.question_label.setText(self._tr.tr("simulation.question_failed"))
        self.retry_button.setVisible(True)
        self.notify.emit(message, "error")
        self._update_controls()

    def _on_question_finished(self) -> None:
        if self.sender() is self._question_task:
            self._question_task = None

    # -- answering ---------------------------------------------------------
    def _on_answer_changed(self) -> None:
        if not self._transcribing:
            self._answer_source = "keyboard"
        self._update_word_count()
        self._update_controls()

    def _update_word_count(self) -> None:
        words = len(self.answer_edit.toPlainText().split())
        self.word_count.setText(self._tr.tr("simulation.word_count", count=words))

    def _update_controls(self) -> None:
        ready = bool(
            self._run is not None
            and self._question
            and not self._loading_question
            and not self._submitting
            and not self._evaluated_current
            and not self._transcribing
        )
        has_key = self.services.app_settings.ai_ready
        recording = self._recorder.is_recording
        self.answer_edit.setEnabled(ready and not recording)
        self.record_button.setEnabled(ready and has_key)
        self.record_button.setText(
            self._tr.tr("simulation.stop_recording" if recording else "simulation.start_recording")
        )
        self.record_button.setIcon(
            icons.icon(
                "stop" if recording else "mic",
                COLORS["DANGER"] if recording else COLORS["TEXT_SOFT"],
                15,
            )
        )
        self.record_button.setProperty("recording", "true" if recording else "false")
        self.record_button.style().unpolish(self.record_button)
        self.record_button.style().polish(self.record_button)
        self.submit_button.setVisible(not self._evaluated_current)
        self.submit_button.setEnabled(
            ready
            and not recording
            and has_key
            and bool(self.answer_edit.toPlainText().strip())
        )
        self.submit_button.setText(
            self._tr.tr("simulation.submitting" if self._submitting else "simulation.submit")
        )
        self.exit_button.setEnabled(self._report_task is None)
        self._update_word_count()

    def _submit_answer(self) -> None:
        if (
            self._run is None
            or not self._question
            or self._submitting
            or self._evaluated_current
            or self._recorder.is_recording
        ):
            return
        answer = self.answer_edit.toPlainText().strip()
        if len(answer) < 2:
            self.notify.emit(self._tr.tr("simulation.answer_required"), "warning")
            return
        if not self.services.app_settings.ai_ready:
            self.notify.emit(self._tr.tr("simulation.api_required"), "warning")
            return
        self._submitting = True
        self._update_controls()
        self.eval_loading_label.setText(self._tr.tr("simulation.evaluating"))
        self.eval_stack.setCurrentWidget(self.eval_stack.widget(1))
        self.eval_overall_label.setVisible(False)
        self.next_button.setVisible(False)
        self.saved_pill.setVisible(False)
        run, turns = self._run, list(self._turns)
        question = self._question
        source = self._answer_source
        save = self.save_checkbox.isChecked()
        handle = self.services.runner.submit(
            lambda: self.services.simulation.submit_answer(
                run, question, answer, source, turns, save_to_memory=save
            )
        )
        self._answer_task = handle
        handle.succeeded.connect(self._on_answer_evaluated)
        handle.failed.connect(self._on_answer_failed)
        handle.finished.connect(self._on_answer_finished)

    def _on_answer_evaluated(self, turn: SimulationTurn) -> None:
        if self.sender() is not self._answer_task:
            return
        self._submitting = False
        self._turns.append(turn)
        self._evaluated_current = True
        self._render_evaluation(turn)
        self._update_progress()
        self._update_controls()

    def _on_answer_failed(self, message: str) -> None:
        if self.sender() is not self._answer_task:
            return
        self._submitting = False
        self.eval_stack.setCurrentIndex(0)
        self.notify.emit(message, "error")
        self._update_controls()

    def _on_answer_finished(self) -> None:
        if self.sender() is self._answer_task:
            self._answer_task = None

    def _render_evaluation(self, turn: SimulationTurn) -> None:
        for key, _label, _accent in _SCORE_SPECS:
            self._score_rows[key].set_value(getattr(turn, key))
        self.eval_overall_label.setText(f"{turn.overall}/100")
        self.eval_overall_label.setVisible(True)
        self.feedback_label.setText(turn.feedback or "—")
        self.strengths_label.setText(
            _bullets(turn.strengths, self._tr.tr("simulation.none"))
        )
        self.missing_label.setText(
            _bullets(turn.missing_information, self._tr.tr("simulation.none"))
        )
        self.improved_view.setPlainText(turn.improved_answer or "—")
        self.saved_pill.set_kind("ok" if turn.saved_entry_id else "", "")
        self.saved_pill.setText(
            self._tr.tr(
                "simulation.saved_qa" if turn.saved_entry_id else "simulation.not_saved_qa"
            )
        )
        self.saved_pill.setVisible(True)
        self.next_button.setVisible(True)
        self._update_next_label()
        self.eval_stack.setCurrentWidget(self.eval_stack.widget(2))

    def _update_next_label(self) -> None:
        if self._run is None:
            return
        finish = len(self._turns) >= self._run.question_limit
        self.next_button.setText(
            self._tr.tr("simulation.finish" if finish else "simulation.next_question")
        )

    def _advance(self) -> None:
        if self._run is None:
            return
        if len(self._turns) >= self._run.question_limit:
            self._generate_report()
        else:
            self._request_question()

    # -- microphone --------------------------------------------------------
    def _toggle_recording(self) -> None:
        if self._recorder.is_recording:
            self._stop_recording()
        else:
            self._start_recording()

    def _start_recording(self) -> None:
        if self._run is None or not self._question or self._submitting:
            return
        if not self.services.app_settings.ai_ready:
            self.notify.emit(self._tr.tr("simulation.api_required"), "warning")
            return
        if not ConfirmDialog.ask(
            self.window(),
            self._tr.tr("transcript.consent_title"),
            self._tr.tr("transcript.consent_body"),
            self._tr.tr("transcript.consent_accept"),
            self._tr.tr("dialog.cancel"),
            danger=False,
        ):
            return
        try:
            self._recorder.start(self.services.app_settings.get_str("stt.device", ""))
        except Exception as exc:  # noqa: BLE001 - audio backend failures
            self.notify.emit(str(exc), "error")
            return
        self._record_started = time.monotonic()
        self._record_timer.start()
        self.record_timer_label.setVisible(True)
        self.record_timer_label.setText("00:00")
        self.level_meter.set_value(15, animate=False)
        self._set_mic_status("simulation.recording")
        self._update_controls()

    def _stop_recording(self) -> None:
        if not self._recorder.is_recording:
            return
        self._record_timer.stop()
        self.record_timer_label.setVisible(False)
        self.level_meter.set_value(0, animate=False)
        try:
            path = self._recorder.stop()
        except Exception as exc:  # noqa: BLE001 - audio backend failures
            self.notify.emit(str(exc), "error")
            self._set_mic_status("simulation.mic_ready")
            self._update_controls()
            return
        self._update_controls()
        if path is None:
            self._set_mic_status("simulation.mic_ready")
            return
        self._pending_audio = Path(path)
        self._transcribing = True
        self._set_mic_status("simulation.transcribing")
        self._update_controls()
        run = self._run
        language = run.language if run is not None else None
        handle = self.services.runner.submit(
            lambda: self.services.transcription.transcribe_file(
                Path(path), language=language, diarize=False
            )
        )
        self._stt_task = handle
        handle.succeeded.connect(self._on_transcribed)
        handle.failed.connect(self._on_transcription_failed)
        handle.finished.connect(self._on_transcription_finished)

    def _on_transcribed(self, result) -> None:
        if self.sender() is not self._stt_task:
            return
        text = (getattr(result, "text", "") or "").strip()
        self._transcribing = False
        if text:
            self.answer_edit.blockSignals(True)
            self.answer_edit.setPlainText(text)
            self.answer_edit.blockSignals(False)
            self._answer_source = "microphone"
            self._set_mic_status("simulation.transcription_ready")
            self.answer_edit.setFocus(Qt.OtherFocusReason)
        else:
            self._set_mic_status("simulation.transcription_empty")
            self.notify.emit(self._tr.tr("simulation.transcription_empty"), "warning")
        self._update_word_count()
        self._update_controls()

    def _on_transcription_failed(self, message: str) -> None:
        if self.sender() is not self._stt_task:
            return
        self._transcribing = False
        self._set_mic_status("simulation.mic_ready")
        self.notify.emit(message, "error")
        self._update_controls()

    def _on_transcription_finished(self) -> None:
        if self.sender() is not self._stt_task:
            return
        self._stt_task = None
        self._transcribing = False
        path, self._pending_audio = self._pending_audio, None
        if path is not None:
            try:
                Path(path).unlink(missing_ok=True)
            except OSError:
                pass
        self._update_controls()

    def _on_api_key_changed(self, _has_key: bool) -> None:
        if self.stack.currentWidget() is self.setup_view:
            self._refresh_setup()
        self._update_controls()

    def _on_level(self, level: float) -> None:
        if self._recorder.is_recording:
            self.level_meter.set_value(int(max(0.0, min(1.0, level)) * 100), animate=False)

    def _tick_recording(self) -> None:
        if not self._recorder.is_recording:
            return
        seconds = max(0, int(time.monotonic() - self._record_started))
        self.record_timer_label.setText(f"{seconds // 60:02d}:{seconds % 60:02d}")

    def _on_recorder_error(self, message: str) -> None:
        if self._recorder.is_recording:
            try:
                self._recorder.cancel()
            except Exception:  # noqa: BLE001 - best-effort cleanup
                pass
        self._record_timer.stop()
        self.record_timer_label.setVisible(False)
        self.level_meter.set_value(0, animate=False)
        self._set_mic_status("simulation.mic_ready")
        self._update_controls()
        self.notify.emit(message, "error")

    def _set_mic_status(self, key: str) -> None:
        self._mic_status_key = key
        self.mic_status.setText(self._tr.tr(key))

    def _copy_improved(self) -> None:
        text = self.improved_view.toPlainText().strip()
        if not text:
            return
        QApplication.clipboard().setText(text)
        self.notify.emit(self._tr.tr("common.copied"), "success")

    # -- report ------------------------------------------------------------
    def _generate_report(self) -> None:
        if self._run is None or not self._turns or self._report_task is not None:
            return
        run, turns = self._run, list(self._turns)
        self._submitting = True
        self.next_button.setEnabled(False)
        self.next_button.setText(self._tr.tr("simulation.generating_report"))
        self.eval_loading_label.setText(self._tr.tr("simulation.generating_report"))
        self.eval_stack.setCurrentWidget(self.eval_stack.widget(1))
        self._update_controls()
        handle = self.services.runner.submit(
            lambda: self.services.simulation.generate_report(run, turns)
        )
        self._report_task = handle
        handle.succeeded.connect(self._on_report_ready)
        handle.failed.connect(self._on_report_failed)
        handle.finished.connect(self._on_report_finished)

    def _on_report_ready(self, report: SimulationReport) -> None:
        if self.sender() is not self._report_task:
            return
        self._submitting = False
        self.next_button.setEnabled(True)
        self.notify.emit(self._tr.tr("simulation.report_saved"), "success")
        self._show_report(report)

    def _on_report_failed(self, message: str) -> None:
        if self.sender() is not self._report_task:
            return
        self._submitting = False
        self.next_button.setEnabled(True)
        self._update_next_label()
        self.eval_stack.setCurrentWidget(self.eval_stack.widget(2))
        self.notify.emit(message, "error")

    def _on_report_finished(self) -> None:
        if self.sender() is self._report_task:
            self._report_task = None
            self._update_controls()

    def _show_report(self, report: SimulationReport) -> None:
        self._report = report
        self.stack.setCurrentWidget(self.report_view)
        self._render_report(report)
        self._reload_recent()

    def _render_report(self, report: SimulationReport) -> None:
        self.report_overall.setText(str(report.overall))
        self.report_overall_caption.setText(self._tr.tr("simulation.report_out_of"))
        self.report_summary.setText(report.summary)
        for key, _label, _accent in _SCORE_SPECS:
            _title, value = self._report_metrics[key]
            value.setText(str(getattr(report, key)))
        self.report_strengths.setText(
            _bullets(report.strengths, self._tr.tr("simulation.none"))
        )
        self.report_improvements.setText(
            _bullets(report.improvements, self._tr.tr("simulation.none"))
        )
        self.report_next_steps.setText(
            _bullets(report.next_steps, self._tr.tr("simulation.none"))
        )
        self._render_question_review()

    def _render_question_review(self) -> None:
        if not self._turns:
            self.report_review.setHtml("")
            return
        parts = [f"<div style='font-family:Segoe UI; color:{COLORS['TEXT_SOFT']};'>"]
        for index, turn in enumerate(self._turns, start=1):
            feedback = html.escape(turn.feedback or "—").replace("\n", "<br>")
            answer = html.escape(turn.answer or "—").replace("\n", "<br>")
            improved = html.escape(turn.improved_answer or "—").replace("\n", "<br>")
            parts.append(
                f"<div style='margin-bottom:18px;'>"
                f"<p style='color:{COLORS['ACCENT_TEXT']}; font-weight:600;'>"
                f"Q{index} · {turn.overall}/100</p>"
                f"<p style='color:{COLORS['TEXT']}; font-size:13px;'>"
                f"{html.escape(turn.question)}</p>"
                f"<p><span style='color:{COLORS['MUTED']};'>"
                f"{html.escape(self._tr.tr('simulation.answer_you'))}</span><br>{answer}</p>"
                f"<p><span style='color:{COLORS['MUTED']};'>"
                f"{html.escape(self._tr.tr('simulation.improved_title'))}</span><br>{improved}</p>"
                f"<p><span style='color:{COLORS['MUTED']};'>"
                f"{html.escape(self._tr.tr('simulation.feedback_title'))}</span><br>{feedback}</p>"
                f"</div><hr style='border:none; border-top:1px solid {COLORS['BORDER']};'>"
            )
        parts.append("</div>")
        self.report_review.setHtml("".join(parts))

    def _copy_report(self) -> None:
        if self._report is None:
            return
        report = self._report
        lines = [
            self._tr.tr("simulation.report_title"),
            f"{self._tr.tr('simulation.report_overall')}: {report.overall}/100",
            f"{self._tr.tr('simulation.score_relevance')}: {report.relevance}",
            f"{self._tr.tr('simulation.score_clarity')}: {report.clarity}",
            f"{self._tr.tr('simulation.score_technical')}: {report.technical}",
            f"{self._tr.tr('simulation.score_communication')}: {report.communication}",
            "",
            report.summary,
            "",
            self._tr.tr("simulation.report_strengths"),
            *[f"• {item}" for item in report.strengths],
            "",
            self._tr.tr("simulation.report_improvements"),
            *[f"• {item}" for item in report.improvements],
            "",
            self._tr.tr("simulation.report_next_steps"),
            *[f"• {item}" for item in report.next_steps],
        ]
        QApplication.clipboard().setText("\n".join(lines))
        self.notify.emit(self._tr.tr("common.copied"), "success")

    # -- lifecycle ---------------------------------------------------------
    def on_shown(self) -> None:
        if self.stack.currentWidget() is self.setup_view:
            self._refresh_setup()

    def hideEvent(self, event) -> None:  # noqa: N802
        window = self.window()
        if (
            self._recorder.is_recording
            and window is not None
            and not window.isMinimized()
            and window.isVisible()
        ):
            self._recorder.cancel()
            self._record_timer.stop()
            self.record_timer_label.setVisible(False)
            self.level_meter.set_value(0, animate=False)
            self._set_mic_status("simulation.mic_ready")
            self._update_controls()
        super().hideEvent(event)

    def retranslate(self) -> None:
        self.header.retranslate()
        self.mode_card.set_title(self._tr.tr("simulation.modes_title"))
        self.mode_card.set_subtitle(self._tr.tr("simulation.modes_subtitle"))
        self.options_card.set_title(self._tr.tr("simulation.options_title"))
        self.options_card.set_subtitle(self._tr.tr("simulation.options_subtitle"))
        self.recent_card.set_title(self._tr.tr("simulation.recent_title"))
        self.recent_card.set_subtitle(self._tr.tr("simulation.recent_subtitle"))
        for mode, button in self._mode_buttons.items():
            button.setText(self._tr.tr(f"simulation.mode_{mode}"))
            button.setToolTip(self._tr.tr(f"simulation.mode_{mode}_hint"))
        self._select_mode(self._mode)
        for label, key in self._setup_labels:
            label.setText(self._tr.tr(key))
        for label, key in self._setup_hints:
            label.setText(self._tr.tr(key))
        self.role_edit.setPlaceholderText(self._tr.tr("simulation.role_placeholder"))
        self.company_edit.setPlaceholderText(self._tr.tr("simulation.company_placeholder"))
        self.save_checkbox.setText(self._tr.tr("simulation.save_answers"))
        self.save_hint.setText(self._tr.tr("simulation.save_answers_hint"))
        self.api_hint.setText(self._tr.tr("simulation.api_required"))
        self.start_button.setText(self._tr.tr("simulation.start"))
        self.consent_label.setText(self._tr.tr("simulation.consent_note"))

        self.interviewer_hint.setText(self._tr.tr("simulation.interviewer_hint"))
        self.answer_title.setText(self._tr.tr("simulation.answer_label"))
        self.answer_hint.setText(self._tr.tr("simulation.answer_hint"))
        self.answer_edit.setPlaceholderText(self._tr.tr("simulation.answer_placeholder"))
        self.record_button.setToolTip(self._tr.tr("simulation.mic_tooltip"))
        self.copy_button.setToolTip(self._tr.tr("simulation.copy_improved"))
        self.exit_button.setText(self._tr.tr("simulation.exit"))
        self.retry_button.setText(self._tr.tr("simulation.retry"))
        self.question_card.set_title(self._tr.tr("simulation.question_card_title"))
        self.question_card.set_subtitle("")
        self.evaluation_card.set_title(self._tr.tr("simulation.eval_title"))
        self.evaluation_card.set_subtitle(self._tr.tr("simulation.eval_subtitle"))
        self.eval_empty_title.setText(self._tr.tr("simulation.eval_empty_title"))
        self.eval_empty_body.setText(self._tr.tr("simulation.eval_empty_body"))
        self.feedback_title.setText(self._tr.tr("simulation.feedback_title"))
        self.strengths_title.setText(self._tr.tr("simulation.strengths_title"))
        self.missing_title.setText(self._tr.tr("simulation.missing_title"))
        self.improved_title.setText(self._tr.tr("simulation.improved_title"))
        self.improved_hint.setText(self._tr.tr("simulation.improved_hint"))
        for row in self._score_rows.values():
            row.retranslate()
        self._set_mic_status(self._mic_status_key)
        if not self._question:
            if self._loading_question:
                self.question_label.setText(self._tr.tr("simulation.question_loading"))
            elif self._question_failed:
                self.question_label.setText(self._tr.tr("simulation.question_failed"))
        if self._turns and self._evaluated_current:
            self.saved_pill.setText(
                self._tr.tr(
                    "simulation.saved_qa"
                    if self._turns[-1].saved_entry_id
                    else "simulation.not_saved_qa"
                )
            )
        self._update_run_pills()
        self._update_progress()
        self._update_next_label()
        self._update_word_count()
        self._update_controls()

        for label, key in self._report_titles:
            label.setText(self._tr.tr(key))
        self.report_eyebrow.setText(self._tr.tr("simulation.report_eyebrow"))
        self.report_hero_title.setText(self._tr.tr("simulation.report_title"))
        self.report_overall_caption.setText(self._tr.tr("simulation.report_out_of"))
        self.report_copy_button.setText(self._tr.tr("simulation.copy_report"))
        self.report_new_button.setText(self._tr.tr("simulation.new_simulation"))
        self.report_strengths_card.set_title(self._tr.tr("simulation.report_strengths"))
        self.report_strengths_card.set_subtitle(
            self._tr.tr("simulation.report_strengths_hint")
        )
        self.report_improvements_card.set_title(
            self._tr.tr("simulation.report_improvements")
        )
        self.report_improvements_card.set_subtitle(
            self._tr.tr("simulation.report_improvements_hint")
        )
        self.report_next_card.set_title(self._tr.tr("simulation.report_next_steps"))
        self.report_next_card.set_subtitle(
            self._tr.tr("simulation.report_next_steps_hint")
        )
        self.report_review_card.set_title(self._tr.tr("simulation.report_questions"))
        self.report_review_card.set_subtitle(
            self._tr.tr("simulation.report_questions_hint")
        )
        if self._report is not None:
            self._render_report(self._report)
        self._reload_recent()
        self._refresh_setup()
