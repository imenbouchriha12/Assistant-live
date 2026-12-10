"""Reusable UI building blocks."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPropertyAnimation, QSize, Qt, Signal
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from ui import icons
from ui.theme import COLORS


class BasePage(QWidget):
    """Page contract: language changes fan out via ``retranslate``."""

    notify = Signal(str, str)

    def retranslate(self) -> None:  # pragma: no cover - overridden
        pass

    def on_shown(self) -> None:  # pragma: no cover - overridden
        pass


class PageHeader(QWidget):
    def __init__(self, tr, title_key: str, subtitle_key: str, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._title_key = title_key
        self._subtitle_key = subtitle_key

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(16)

        texts = QVBoxLayout()
        texts.setContentsMargins(0, 0, 0, 0)
        texts.setSpacing(3)
        self.title = QLabel()
        self.title.setObjectName("PageTitle")
        self.subtitle = QLabel()
        self.subtitle.setObjectName("PageSubtitle")
        self.subtitle.setWordWrap(True)
        texts.addWidget(self.title)
        texts.addWidget(self.subtitle)
        layout.addLayout(texts, 1)

        self.actions = QHBoxLayout()
        self.actions.setSpacing(8)
        self.actions.setContentsMargins(0, 0, 0, 0)
        layout.addLayout(self.actions)
        self.retranslate()

    def add_action(self, widget: QWidget) -> None:
        self.actions.addWidget(widget, 0, Qt.AlignVCenter)

    def set_title_text(self, text: str) -> None:
        self.title.setText(text)

    def retranslate(self) -> None:
        self.title.setText(self._tr.tr(self._title_key))
        self.subtitle.setText(self._tr.tr(self._subtitle_key))
        horizontal = Qt.AlignRight if self._tr.is_rtl else Qt.AlignLeft
        alignment = horizontal | Qt.AlignAbsolute | Qt.AlignVCenter
        self.title.setAlignment(alignment)
        self.subtitle.setAlignment(alignment)


class Card(QFrame):
    def __init__(self, parent=None, object_name: str = "Card") -> None:
        super().__init__(parent)
        self.setObjectName(object_name)


class StatusPill(QLabel):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Pill")
        self.setAlignment(Qt.AlignCenter)
        self.set_kind("", "")

    def set_kind(self, kind: str, text: str) -> None:
        self.setText(text)
        self.setProperty("kind", kind)
        self._repolish()

    def _repolish(self) -> None:
        self.style().unpolish(self)
        self.style().polish(self)


def icon_button(
    name: str, tooltip: str = "", color: str = COLORS["MUTED"], size: int = 18
) -> QToolButton:
    button = QToolButton()
    button.setObjectName("IconButton")
    button.setIcon(icons.icon(name, color, size))
    button.setIconSize(QSize(size, size))
    button.setCursor(Qt.PointingHandCursor)
    if tooltip:
        button.setToolTip(tooltip)
    return button


def pill(text: str = "", kind: str = "") -> QLabel:
    label = QLabel(text)
    label.setObjectName("Pill")
    label.setProperty("kind", kind)
    label.setAlignment(Qt.AlignCenter)
    return label


def divider() -> QFrame:
    line = QFrame()
    line.setObjectName("Divider")
    line.setFixedHeight(1)
    line.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
    return line


def hline_spacer(text_layout) -> None:  # pragma: no cover - helper
    text_layout.addStretch(1)


def primary_button(text: str = "", icon_name: str | None = None) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("Primary")
    button.setCursor(Qt.PointingHandCursor)
    if icon_name:
        button.setIcon(icons.icon(icon_name, "#FFFFFF", 16))
    return button


def secondary_button(text: str = "", icon_name: str | None = None) -> QPushButton:
    button = QPushButton(text)
    button.setCursor(Qt.PointingHandCursor)
    if icon_name:
        button.setIcon(icons.icon(icon_name, COLORS["TEXT_SOFT"], 15))
    return button


def fade_in(widget: QWidget, duration: int = 220) -> None:
    """Subtle page transition; reuses one opacity effect per widget."""
    effect = getattr(widget, "_fade_effect", None)
    if effect is None:
        effect = QGraphicsOpacityEffect(widget)
        widget.setGraphicsEffect(effect)  # type: ignore[attr-defined]
        widget._fade_effect = effect  # type: ignore[attr-defined]
    animation = QPropertyAnimation(effect, b"opacity", widget)
    animation.setDuration(duration)
    animation.setStartValue(0.35)
    animation.setEndValue(1.0)
    animation.setEasingCurve(QEasingCurve.OutCubic)
    widget._fade_anim = animation  # type: ignore[attr-defined]
    animation.start()
