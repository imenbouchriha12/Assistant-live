"""Practice mode: rehearse prepared answers one question at a time."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QButtonGroup,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSpacerItem,
    QStackedWidget,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from models.entities import KnowledgeEntry
from ui import icons
from ui.base import StatusPill, primary_button, secondary_button
from ui.dialogs.knowledge import category_label
from ui.theme import COLORS


def _difficulty_label(tr, slug: str) -> str:
    if not slug:
        return ""
    key = f"qa.difficulty.{slug}"
    text = tr.tr(key)
    return text if text != key else slug.replace("_", " ").title()


class PracticeDialog(QDialog):
    """Question-by-question rehearsal with reveal and self-rating."""

    def __init__(self, parent, tr, entries: list[KnowledgeEntry]) -> None:
        super().__init__(parent)
        self._tr = tr
        self._entries = list(entries)
        self._index = 0
        self._revealed = False
        self._reviewed = 0

        self.setObjectName("PracticeDialog")
        self.setWindowTitle(tr.tr("practice.title"))
        self.setModal(True)
        self.setMinimumSize(680, 560)

        self._stack = QStackedWidget()
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self._stack)
        self._stack.addWidget(self._build_session())
        self._stack.addWidget(self._build_summary())
        self._show_current()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_session(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(26, 22, 26, 20)
        layout.setSpacing(14)

        header = QHBoxLayout()
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title = QLabel(self._tr.tr("practice.title"))
        title.setObjectName("DialogTitle")
        subtitle = QLabel(self._tr.tr("practice.subtitle"))
        subtitle.setObjectName("Hint")
        subtitle.setWordWrap(True)
        texts.addWidget(title)
        texts.addWidget(subtitle)
        header.addLayout(texts, 1)
        self.counter_pill = StatusPill()
        self.counter_pill.set_kind("accent", "")
        header.addWidget(self.counter_pill, 0, Qt.AlignVCenter)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("Card")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(22, 20, 22, 20)
        card_layout.setSpacing(10)

        meta = QHBoxLayout()
        meta.setSpacing(6)
        self.category_pill = StatusPill()
        self.difficulty_pill = StatusPill()
        meta.addWidget(self.category_pill, 0, Qt.AlignVCenter)
        meta.addWidget(self.difficulty_pill, 0, Qt.AlignVCenter)
        meta.addStretch(1)
        card_layout.addLayout(meta)

        self.question_label = QLabel()
        self.question_label.setObjectName("PracticeQuestion")
        self.question_label.setWordWrap(True)
        self.question_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.question_label.setSizePolicy(
            QSizePolicy.Preferred, QSizePolicy.Fixed
        )
        card_layout.addWidget(self.question_label)

        self.hint_label = QLabel()
        self.hint_label.setObjectName("Hint")
        self.hint_label.setWordWrap(True)
        self.hint_label.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        card_layout.addWidget(self.hint_label)
        card_layout.addSpacing(2)
        self._card_layout = card_layout
        self._top_spacer = QSpacerItem(
            0, 0, QSizePolicy.Minimum, QSizePolicy.Expanding
        )
        card_layout.addItem(self._top_spacer)

        reveal_row = QHBoxLayout()
        self.reveal_button = primary_button("", "eye")
        self.reveal_button.clicked.connect(self._reveal)
        reveal_row.addWidget(self.reveal_button)
        reveal_row.addStretch(1)
        card_layout.addLayout(reveal_row)

        self.answer_label = QLabel()
        self.answer_label.setObjectName("FormLabel")
        self.answer_label.setVisible(False)
        card_layout.addWidget(self.answer_label)
        card_layout.addSpacing(2)
        self.answer_view = QTextBrowser()
        self.answer_view.setObjectName("PreviewBody")
        self.answer_view.setFrameShape(QFrame.NoFrame)
        self.answer_view.setMinimumHeight(180)
        self.answer_view.setVisible(False)
        card_layout.addWidget(self.answer_view, 1)

        self.alternatives_label = QLabel()
        self.alternatives_label.setObjectName("Hint")
        self.alternatives_label.setWordWrap(True)
        self.alternatives_label.setVisible(False)
        card_layout.addWidget(self.alternatives_label)

        self.rating_label = QLabel()
        self.rating_label.setObjectName("FormLabel")
        rating_row = QHBoxLayout()
        rating_row.setSpacing(6)
        self.rating_group = QButtonGroup(self)
        self.rating_group.setExclusive(True)
        self.rating_buttons: dict[str, QPushButton] = {}
        for key in ("again", "good", "easy"):
            button = QPushButton()
            button.setObjectName("Chip")
            button.setCheckable(True)
            button.setCursor(Qt.PointingHandCursor)
            button.clicked.connect(
                lambda _checked=False, value=key: self._rate(value)
            )
            self.rating_group.addButton(button)
            rating_row.addWidget(button)
            self.rating_buttons[key] = button
        rating_row.addStretch(1)
        self._rating_widget = QWidget()
        rating_widget_layout = QVBoxLayout(self._rating_widget)
        rating_widget_layout.setContentsMargins(0, 0, 0, 0)
        rating_widget_layout.setSpacing(6)
        rating_widget_layout.addWidget(self.rating_label)
        rating_widget_layout.addLayout(rating_row)
        self._rating_widget.setVisible(False)
        card_layout.addWidget(self._rating_widget)

        layout.addWidget(card, 1)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        hint = QLabel(self._tr.tr("practice.keyboard_hint"))
        hint.setObjectName("Hint")
        footer.addWidget(hint, 1)
        self.close_button = secondary_button(self._tr.tr("common.close"))
        self.close_button.clicked.connect(self.reject)
        footer.addWidget(self.close_button)
        self.next_button = primary_button("", "arrow-right")
        self.next_button.clicked.connect(self._next)
        footer.addWidget(self.next_button)
        layout.addLayout(footer)
        return page

    def _build_summary(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(32, 32, 32, 24)
        layout.setSpacing(10)
        layout.addStretch(1)
        icon_label = QLabel()
        icon_label.setPixmap(icons.pixmap("sparkles", COLORS["SUCCESS"], 42))
        icon_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(icon_label)
        self.summary_title = QLabel()
        self.summary_title.setObjectName("EmptyTitle")
        self.summary_title.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.summary_title)
        self.summary_body = QLabel()
        self.summary_body.setObjectName("EmptyBody")
        self.summary_body.setAlignment(Qt.AlignCenter)
        self.summary_body.setWordWrap(True)
        layout.addWidget(self.summary_body)
        layout.addSpacing(8)
        buttons = QHBoxLayout()
        buttons.addStretch(1)
        self.restart_button = secondary_button("", "refresh")
        self.restart_button.clicked.connect(self._restart)
        buttons.addWidget(self.restart_button)
        self.finish_button = primary_button(self._tr.tr("common.close"))
        self.finish_button.clicked.connect(self.accept)
        buttons.addWidget(self.finish_button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        layout.addStretch(1)
        return page

    # -- behaviour ---------------------------------------------------------
    def _show_current(self) -> None:
        self._revealed = False
        if not self._entries:
            self.counter_pill.setText("0 / 0")
            self.question_label.setText(self._tr.tr("practice.no_questions"))
            self.reveal_button.setVisible(False)
            self.next_button.setVisible(False)
            return
        entry = self._entries[self._index]
        self.counter_pill.setText(
            self._tr.tr(
                "practice.counter", current=self._index + 1, total=len(self._entries)
            )
        )
        self.category_pill.set_kind(
            "accent", category_label(self._tr, entry.category)
        )
        self.difficulty_pill.setText(
            _difficulty_label(self._tr, entry.difficulty)
        )
        self.difficulty_pill.setVisible(bool(entry.difficulty))
        self.question_label.setText(entry.title)
        self.hint_label.setText(self._tr.tr("practice.hint"))
        self.hint_label.setVisible(True)
        self.reveal_button.setVisible(True)
        self.reveal_button.setText(self._tr.tr("practice.reveal"))
        self.answer_label.setText(self._tr.tr("practice.answer_title"))
        self.answer_label.setVisible(False)
        self.answer_view.setVisible(False)
        self.alternatives_label.setVisible(False)
        self._rating_widget.setVisible(False)
        self._top_spacer.changeSize(
            0, 0, QSizePolicy.Minimum, QSizePolicy.Expanding
        )
        self._card_layout.invalidate()
        for button in self.rating_buttons.values():
            button.setChecked(False)
        is_last = self._index >= len(self._entries) - 1
        self.next_button.setText(
            self._tr.tr("practice.finish" if is_last else "practice.next")
        )

    def _reveal(self) -> None:
        if not self._entries or self._revealed:
            return
        entry = self._entries[self._index]
        self._revealed = True
        self.hint_label.setVisible(False)
        self.reveal_button.setVisible(False)
        self._top_spacer.changeSize(
            0, 0, QSizePolicy.Minimum, QSizePolicy.Fixed
        )
        self._card_layout.invalidate()
        self.answer_view.setMarkdown(entry.content)
        self.answer_label.setVisible(True)
        self.answer_view.setVisible(True)
        if entry.alternative_questions:
            self.alternatives_label.setText(
                self._tr.tr(
                    "practice.alternatives",
                    questions=" · ".join(entry.alternative_questions),
                )
            )
            self.alternatives_label.setVisible(True)
        self.rating_label.setText(self._tr.tr("practice.rate"))
        self._rating_widget.setVisible(True)

    def _rate(self, _value: str) -> None:
        if self._revealed:
            self._reviewed = max(self._reviewed, self._index + 1)

    def _next(self) -> None:
        if not self._entries:
            self.accept()
            return
        if self._index >= len(self._entries) - 1:
            self._show_summary()
            return
        self._index += 1
        self._show_current()

    def _show_summary(self) -> None:
        self._reviewed = max(self._reviewed, len(self._entries))
        self.summary_title.setText(self._tr.tr("practice.finish_title"))
        self.summary_body.setText(
            self._tr.tr("practice.finish_body", count=self._reviewed)
        )
        self.restart_button.setText(self._tr.tr("practice.restart"))
        self._stack.setCurrentIndex(1)

    def _restart(self) -> None:
        self._index = 0
        self._reviewed = 0
        self._show_current()
        self._stack.setCurrentIndex(0)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Space,) and not self._revealed:
            self._reveal()
            event.accept()
            return
        if event.key() in (Qt.Key_Right, Qt.Key_Down):
            self._next()
            event.accept()
            return
        if event.key() == Qt.Key_Escape:
            self.reject()
            return
        super().keyPressEvent(event)

    def retranslate(self) -> None:
        self.setWindowTitle(self._tr.tr("practice.title"))
        self.reveal_button.setText(self._tr.tr("practice.reveal"))
        self.rating_label.setText(self._tr.tr("practice.rate"))
        for key, button in self.rating_buttons.items():
            button.setText(self._tr.tr(f"practice.rating_{key}"))
        self.close_button.setText(self._tr.tr("common.close"))
        self.restart_button.setText(self._tr.tr("practice.restart"))
        self.finish_button.setText(self._tr.tr("common.close"))
