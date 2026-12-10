"""Reusable dashboard widgets: stat cards, section cards, meters, segments."""

from __future__ import annotations

from PySide6.QtCore import (
    Property,
    QEasingCurve,
    QPropertyAnimation,
    QSize,
    Qt,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import QColor, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ui import icons
from ui.theme import COLORS


def _tint(color: str, alpha: int = 40) -> str:
    qcolor = QColor(color)
    return f"rgba({qcolor.red()}, {qcolor.green()}, {qcolor.blue()}, {alpha})"


class StatCard(QFrame):
    """Compact KPI card with an animated numeric value."""

    clicked = Signal()

    def __init__(
        self,
        icon_name: str,
        accent: str = COLORS["ACCENT_HOVER"],
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("StatCard")
        self.setAttribute(Qt.WA_Hover, True)
        self.setCursor(Qt.PointingHandCursor)
        self.setMinimumHeight(118)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._anim: QVariantAnimation | None = None
        self._value_prefix = ""
        self._value_suffix = ""

        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        layout.setSpacing(6)

        top = QHBoxLayout()
        top.setSpacing(8)
        icon_label = QLabel()
        icon_label.setPixmap(icons.pixmap(icon_name, accent, 17))
        icon_label.setAlignment(Qt.AlignCenter)
        icon_label.setFixedSize(32, 32)
        icon_label.setStyleSheet(
            f"background-color: {_tint(accent, 34)};"
            f"border: 1px solid {_tint(accent, 70)}; border-radius: 9px;"
        )
        top.addWidget(icon_label, 0, Qt.AlignTop)
        top.addStretch(1)
        self.hint_label = QLabel()
        self.hint_label.setObjectName("StatHint")
        self.hint_label.setAlignment(Qt.AlignRight | Qt.AlignTop)
        top.addWidget(self.hint_label, 0, Qt.AlignTop)
        layout.addLayout(top)

        self.value_label = QLabel("—")
        self.value_label.setObjectName("StatValue")
        layout.addWidget(self.value_label)

        self.label_label = QLabel()
        self.label_label.setObjectName("StatLabel")
        self.label_label.setWordWrap(True)
        layout.addWidget(self.label_label)
        layout.addStretch(1)

    def set_texts(self, label: str, hint: str = "") -> None:
        self.label_label.setText(label)
        self.hint_label.setText(hint)
        self.hint_label.setVisible(bool(hint))

    def set_value(self, text: str) -> None:
        self.value_label.setText(text)

    def animate_value(
        self, target: int, prefix: str = "", suffix: str = "", duration: int = 620
    ) -> None:
        if self._anim is not None:
            self._anim.stop()
        self._value_prefix = prefix
        self._value_suffix = suffix
        anim = QVariantAnimation(self)
        anim.setStartValue(0)
        anim.setEndValue(int(target))
        anim.setDuration(duration)
        anim.setEasingCurve(QEasingCurve.OutCubic)
        anim.valueChanged.connect(self._on_anim_value)
        anim.finished.connect(
            lambda: self.value_label.setText(f"{prefix}{target}{suffix}")
        )
        self._anim = anim
        anim.start()

    def _on_anim_value(self, value) -> None:
        self.value_label.setText(
            f"{self._value_prefix}{int(value)}{self._value_suffix}"
        )

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class SectionCard(QFrame):
    """Rounded card with a title row and a vertical body."""

    def __init__(self, title: str = "", subtitle: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 16, 18, 16)
        outer.setSpacing(10)

        self.header = QHBoxLayout()
        self.header.setSpacing(8)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        self.title_label = QLabel(title)
        self.title_label.setObjectName("SectionTitle")
        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("Hint")
        self.subtitle_label.setWordWrap(True)
        self.subtitle_label.setVisible(bool(subtitle))
        texts.addWidget(self.title_label)
        texts.addWidget(self.subtitle_label)
        self.header.addLayout(texts, 1)
        self.header_actions = QHBoxLayout()
        self.header_actions.setSpacing(6)
        self.header.addLayout(self.header_actions)
        outer.addLayout(self.header)

        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        outer.addLayout(self.body, 1)

    def set_title(self, text: str) -> None:
        self.title_label.setText(text)

    def set_subtitle(self, text: str) -> None:
        self.subtitle_label.setText(text)
        self.subtitle_label.setVisible(bool(text))

    def add_action(self, widget: QWidget) -> None:
        self.header_actions.addWidget(widget, 0, Qt.AlignVCenter)

    def add_widget(self, widget: QWidget, stretch: int = 0) -> None:
        self.body.addWidget(widget, stretch)


class Meter(QWidget):
    """Slim animated progress meter with an accent-to-cyan gradient."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._value = 0
        self.setFixedHeight(8)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._anim = QPropertyAnimation(self, b"value", self)
        self._anim.setDuration(620)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)

    def get_value(self) -> int:
        return self._value

    def _set_animated_value(self, value: int) -> None:
        self._value = max(0, min(100, int(value)))
        self.update()

    def set_value(self, value: int, animate: bool = True) -> None:
        target = max(0, min(100, int(value)))
        if not animate:
            self._anim.stop()
            self._set_animated_value(target)
            return
        self._anim.stop()
        self._anim.setStartValue(self._value)
        self._anim.setEndValue(target)
        self._anim.start()

    value = Property(int, get_value, _set_animated_value)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        radius = self.height() / 2
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(COLORS["SURFACE_ALT"]))
        painter.drawRoundedRect(self.rect(), radius, radius)
        if self._value <= 0:
            return
        width = max(self.height(), int(self.width() * self._value / 100))
        gradient = QLinearGradient(0, 0, self.width(), 0)
        gradient.setColorAt(0.0, QColor(COLORS["ACCENT"]))
        gradient.setColorAt(1.0, QColor(COLORS["CYAN"]))
        painter.setBrush(gradient)
        painter.drawRoundedRect(0, 0, width, self.height(), radius, radius)
        # Soft highlight keeps the bar from looking flat on large screens.
        painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
        painter.setBrush(Qt.NoBrush)
        painter.drawRoundedRect(0, 0, width, self.height(), radius, radius)


class SegmentedControl(QFrame):
    """Pill-style scope switcher."""

    changed = Signal(str)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("Segmented")
        self._buttons: dict[str, QPushButton] = {}
        self._current = ""
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(3, 3, 3, 3)
        layout.setSpacing(2)
        self._layout = layout

    def set_options(self, options: list[tuple[str, str]]) -> None:
        existing = list(self._buttons)
        if [key for key, _ in options] != existing:
            for button in self._buttons.values():
                self._group.removeButton(button)
                self._layout.removeWidget(button)
                button.deleteLater()
            self._buttons.clear()
            for key, text in options:
                button = QPushButton(text)
                button.setObjectName("Segment")
                button.setCheckable(True)
                button.setCursor(Qt.PointingHandCursor)
                button.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
                button.clicked.connect(
                    lambda _checked=False, value=key: self._select(value, True)
                )
                self._group.addButton(button)
                self._layout.addWidget(button)
                self._buttons[key] = button
        else:
            for key, text in options:
                self._buttons[key].setText(text)
        if self._current not in self._buttons and self._buttons:
            self._select(next(iter(self._buttons)), False)

    def current(self) -> str:
        return self._current

    def set_current(self, key: str, emit: bool = False) -> None:
        self._select(key, emit)

    def _select(self, key: str, emit: bool) -> None:
        button = self._buttons.get(key)
        if button is None:
            return
        self._current = key
        if not button.isChecked():
            button.setChecked(True)
        if emit:
            self.changed.emit(key)


class ResponsiveCardGrid(QWidget):
    """Grid that reflows its cards between four, two and one columns."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._cards: list[QWidget] = []
        self._columns = 0
        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setHorizontalSpacing(12)
        self._grid.setVerticalSpacing(12)

    def set_cards(self, cards: list[QWidget]) -> None:
        self._cards = list(cards)
        self._columns = 0
        self._relayout()

    def _target_columns(self) -> int:
        width = max(self.width(), self.parentWidget().width() if self.parentWidget() else 0)
        if width >= 950:
            return 4
        if width >= 480:
            return 2
        return 1

    def _relayout(self) -> None:
        columns = self._target_columns()
        if columns == self._columns:
            return
        self._columns = columns
        for card in self._cards:
            self._grid.removeWidget(card)
        for index, card in enumerate(self._cards):
            self._grid.addWidget(card, index // columns, index % columns)
        for column in range(4):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._relayout()


class QuickActionButton(QPushButton):
    def __init__(
        self,
        text: str,
        icon_name: str,
        accent: str = COLORS["ACCENT_HOVER"],
        parent=None,
    ) -> None:
        super().__init__(text, parent)
        self.setObjectName("QuickAction")
        self.setCursor(Qt.PointingHandCursor)
        self.setIcon(icons.icon(icon_name, accent, 16))
        self.setIconSize(QSize(16, 16))
        self.setMinimumHeight(36)
