"""Compact always-on-top window showing the live question and its answer."""

from __future__ import annotations

from PySide6.QtCore import QPoint, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsDropShadowEffect,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QSizeGrip,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import icons
from ui.base import icon_button
from ui.theme import COLORS

_QUESTION_PREVIEW_CHARS = 180
_ANSWER_FONT_DEFAULT = 13
_ANSWER_FONT_MIN = 10
_ANSWER_FONT_MAX = 22
_CAMERA_MARGIN = 12


class CompactOverlay(QWidget):
    """Small frameless window mirroring the current live exchange."""

    expand_requested = Signal()
    mic_requested = Signal()
    font_size_changed = Signal(int)

    def __init__(self, tr, parent=None) -> None:
        super().__init__(
            parent,
            Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint,
        )
        self._tr = tr
        self._question = ""
        self._answer = ""
        self._listening = False
        self._phase = "idle"
        self._drag_offset: QPoint | None = None
        self._user_moved = False
        self._answer_font_size = _ANSWER_FONT_DEFAULT

        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMinimumSize(360, 260)
        self.resize(430, 330)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 16, 16, 16)

        self.card = QFrame()
        self.card.setObjectName("OverlayCard")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(34)
        shadow.setOffset(0, 10)
        shadow.setColor(QColor(0, 0, 0, 170))
        self.card.setGraphicsEffect(shadow)
        outer.addWidget(self.card)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(16, 12, 16, 12)
        card_layout.setSpacing(8)

        header = QHBoxLayout()
        header.setSpacing(8)
        logo = QLabel()
        logo.setPixmap(icons.pixmap("sparkles", COLORS["ACCENT_HOVER"], 16))
        header.addWidget(logo)
        self.title = QLabel()
        self.title.setObjectName("OverlayTitle")
        header.addWidget(self.title)
        self.status = QLabel()
        self.status.setObjectName("OverlayStatus")
        header.addWidget(self.status)
        header.addStretch(1)
        self.recenter_button = icon_button("target", "", COLORS["MUTED"], 16)
        self.recenter_button.setObjectName("OverlayButton")
        self.recenter_button.clicked.connect(self._snap_near_camera)
        header.addWidget(self.recenter_button)
        self.mic_button = icon_button("mic", "", COLORS["MUTED"], 16)
        self.mic_button.setObjectName("OverlayButton")
        self.mic_button.clicked.connect(self.mic_requested.emit)
        header.addWidget(self.mic_button)
        self.expand_button = icon_button("expand", "", COLORS["MUTED"], 16)
        self.expand_button.setObjectName("OverlayButton")
        self.expand_button.clicked.connect(self.expand_requested.emit)
        header.addWidget(self.expand_button)
        close_button = icon_button("x", "", COLORS["MUTED"], 16)
        close_button.setObjectName("OverlayButton")
        close_button.clicked.connect(self.expand_requested.emit)
        header.addWidget(close_button)
        card_layout.addLayout(header)

        self.question_caption = QLabel()
        self.question_caption.setObjectName("OverlayCaption")
        card_layout.addWidget(self.question_caption)
        self.question = QLabel()
        self.question.setObjectName("OverlayQuestion")
        self.question.setWordWrap(True)
        self.question.setTextInteractionFlags(Qt.TextSelectableByMouse)
        card_layout.addWidget(self.question)

        self.answer_caption = QLabel()
        self.answer_caption.setObjectName("OverlayCaption")
        card_layout.addWidget(self.answer_caption)
        self.answer = QPlainTextEdit()
        self.answer.setObjectName("OverlayAnswer")
        self.answer.setReadOnly(True)
        self.answer.setFrameShape(QFrame.NoFrame)
        self.answer.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        answer_row = QHBoxLayout()
        answer_row.setSpacing(4)
        answer_row.addWidget(self.answer, 1)
        scroll_col = QVBoxLayout()
        scroll_col.setSpacing(2)
        self.scroll_up_button = icon_button("chevron-up", "", COLORS["MUTED"], 14)
        self.scroll_up_button.setObjectName("OverlayButton")
        self.scroll_up_button.clicked.connect(lambda: self._scroll_answer(-1))
        scroll_col.addWidget(self.scroll_up_button, 0)
        scroll_col.addStretch(1)
        self.scroll_down_button = icon_button("chevron-down", "", COLORS["MUTED"], 14)
        self.scroll_down_button.setObjectName("OverlayButton")
        self.scroll_down_button.clicked.connect(lambda: self._scroll_answer(1))
        scroll_col.addWidget(self.scroll_down_button, 0)
        answer_row.addLayout(scroll_col)
        card_layout.addLayout(answer_row, 1)

        footer = QHBoxLayout()
        footer.setSpacing(6)
        self.hint = QLabel()
        self.hint.setObjectName("Hint")
        self.hint.setWordWrap(True)
        footer.addWidget(self.hint, 1)
        footer.addWidget(QSizeGrip(self.card), 0, Qt.AlignBottom | Qt.AlignRight)
        card_layout.addLayout(footer)

        self._expand_shortcut = QShortcut(QKeySequence("Ctrl+Shift+M"), self)
        self._expand_shortcut.activated.connect(self.expand_requested.emit)
        for sequence, delta in (
            (QKeySequence.ZoomIn, 1),
            (QKeySequence("Ctrl+="), 1),
            (QKeySequence.ZoomOut, -1),
        ):
            shortcut = QShortcut(sequence, self)
            shortcut.activated.connect(lambda step=delta: self._nudge_font(step))

        self.set_answer_font_size(self._answer_font_size)
        self.retranslate()
        self._refresh()

    # -- state -------------------------------------------------------------
    @property
    def answer_font_size(self) -> int:
        return self._answer_font_size

    def set_answer_font_size(self, size: int) -> None:
        size = max(_ANSWER_FONT_MIN, min(_ANSWER_FONT_MAX, int(size)))
        changed = size != self._answer_font_size
        self._answer_font_size = size
        font = QFont(self.answer.font())
        font.setPointSize(size)
        self.answer.setFont(font)
        self.answer.verticalScrollBar().setSingleStep(
            max(8, self.answer.fontMetrics().height())
        )
        if changed:
            self.font_size_changed.emit(size)

    def _nudge_font(self, delta: int) -> None:
        self.set_answer_font_size(self._answer_font_size + delta)

    def _scroll_answer(self, direction: int) -> None:
        bar = self.answer.verticalScrollBar()
        bar.setValue(bar.value() + direction * bar.singleStep())

    def _set_answer_text(self, text: str) -> None:
        bar = self.answer.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 4
        previous = bar.value()
        self.answer.setPlainText(text)
        bar.setValue(bar.maximum() if follow else min(previous, bar.maximum()))

    def set_listening(self, listening: bool) -> None:
        self._listening = bool(listening)
        self.mic_button.setIcon(
            icons.icon("stop" if self._listening else "mic", COLORS["MUTED"], 16)
        )
        self.mic_button.setToolTip(
            self._tr.tr("overlay.mic_stop" if self._listening else "overlay.mic_start")
        )
        if self._phase in ("idle", "ready"):
            self._phase = "listening" if self._listening else "idle"
        self._refresh()

    def set_question(self, text: str) -> None:
        self._question = " ".join((text or "").split())
        self._answer = ""
        self._phase = "detected" if self._question else (
            "listening" if self._listening else "idle"
        )
        self._set_answer_text("")
        self._refresh()

    def begin_answer(self) -> None:
        self._answer = ""
        self._set_answer_text("")
        self._phase = "answering"
        self._refresh()

    def append_answer(self, delta: str) -> None:
        if not delta:
            return
        self._answer += delta
        self._set_answer_text(self._answer)

    def finish_answer(self, text: str) -> None:
        self._answer = text or self._answer
        self._set_answer_text(self._answer)
        self._phase = "ready"
        self._refresh()

    def set_exchange(self, question: str, answer: str) -> None:
        self._question = " ".join((question or "").split())
        self._answer = answer or ""
        self._set_answer_text(self._answer)
        if self._question and self._answer:
            self._phase = "ready"
        elif self._question:
            self._phase = "detected"
        else:
            self._phase = "listening" if self._listening else "idle"
        self._refresh()

    # -- presentation ------------------------------------------------------
    def _refresh(self) -> None:
        preview = self._question
        if len(preview) > _QUESTION_PREVIEW_CHARS:
            preview = preview[: _QUESTION_PREVIEW_CHARS - 1].rstrip() + "…"
        self.question.setToolTip(self._question)
        self.question.setText(preview or self._tr.tr("overlay.no_question"))
        self.question.setProperty("empty", not self._question)
        self._repolish(self.question)

        key = {
            "idle": "overlay.idle",
            "listening": "overlay.listening",
            "detected": "overlay.detected",
            "answering": "overlay.answering",
            "ready": "overlay.listening" if self._listening else "overlay.idle",
        }.get(self._phase, "overlay.idle")
        self.status.setText(self._tr.tr(key))
        self.status.setProperty("live", self._phase in ("listening", "ready"))
        self.status.setProperty("busy", self._phase in ("detected", "answering"))
        self._repolish(self.status)
        self.hint.setText(
            self._tr.tr("overlay.mic_stop" if self._listening else "overlay.mic_start")
        )
        self.hint.setVisible(not self._answer)

    @staticmethod
    def _repolish(widget: QWidget) -> None:
        widget.style().unpolish(widget)
        widget.style().polish(widget)

    def retranslate(self) -> None:
        self.title.setText(self._tr.tr("overlay.title"))
        self.question_caption.setText(self._tr.tr("overlay.question"))
        self.answer_caption.setText(self._tr.tr("overlay.answer"))
        self.expand_button.setToolTip(self._tr.tr("overlay.expand"))
        self.recenter_button.setToolTip(self._tr.tr("overlay.recenter"))
        self.answer.setToolTip(self._tr.tr("overlay.text_size"))
        self.scroll_up_button.setToolTip(self._tr.tr("overlay.scroll_up"))
        self.scroll_down_button.setToolTip(self._tr.tr("overlay.scroll_down"))
        self.mic_button.setToolTip(
            self._tr.tr("overlay.mic_stop" if self._listening else "overlay.mic_start")
        )
        self._refresh()

    def show_overlay(self) -> None:
        if not self._user_moved:
            self._place_near_camera()
        self.show()
        self.raise_()

    def _snap_near_camera(self) -> None:
        self._user_moved = False
        self._place_near_camera()
        self.raise_()

    def _place_near_camera(self) -> None:
        screen = QApplication.screenAt(self.cursor().pos()) or QApplication.primaryScreen()
        if screen is None:
            return
        area = screen.availableGeometry()
        x = area.center().x() - self.width() // 2
        self.move(x, area.top() + _CAMERA_MARGIN)

    # -- drag --------------------------------------------------------------
    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and event.position().y() <= 80:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._user_moved = True
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        self._drag_offset = None
        super().mouseReleaseEvent(event)
