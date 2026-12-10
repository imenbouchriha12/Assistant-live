"""Non-blocking toast notifications."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPoint, QPropertyAnimation, Qt, QTimer
from PySide6.QtWidgets import (
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QWidget,
)

from models.enums import ToastKind
from ui import icons
from ui.theme import COLORS

_KIND_STYLES = {
    "info": ("sparkles", COLORS["ACCENT_HOVER"]),
    "success": ("check", COLORS["SUCCESS"]),
    "warning": ("bolt", COLORS["WARNING"]),
    "error": ("x", COLORS["DANGER"]),
}


class Toast(QFrame):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("Toast")
        self.setAttribute(Qt.WA_TransparentForMouseEvents, True)
        self.setVisible(False)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 16, 10)
        layout.setSpacing(10)
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(18, 18)
        layout.addWidget(self.icon_label, 0, Qt.AlignVCenter)
        self.text = QLabel()
        self.text.setObjectName("ToastText")
        self.text.setWordWrap(True)
        self.text.setMaximumWidth(420)
        layout.addWidget(self.text, 1)

        self._effect = QGraphicsOpacityEffect(self)
        self._effect.setOpacity(0.0)
        self.setGraphicsEffect(self._effect)
        self._fade = QPropertyAnimation(self._effect, b"opacity", self)
        self._fade.setDuration(180)
        self._fade.setEasingCurve(QEasingCurve.OutCubic)
        self._fade_connected = False

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)

    def show_message(
        self, message: str, kind: ToastKind | str = ToastKind.INFO, msec: int = 4000
    ) -> None:
        kind_value = kind.value if isinstance(kind, ToastKind) else str(kind)
        icon_name, color = _KIND_STYLES.get(kind_value, _KIND_STYLES["info"])
        self.icon_label.setPixmap(icons.pixmap(icon_name, color, 18))
        self.text.setText(message)
        self.setProperty("kind", kind_value)
        self.style().unpolish(self)
        self.style().polish(self)
        self.adjustSize()
        self.reposition()
        self.setVisible(True)
        self.raise_()
        self._fade.stop()
        self._fade.setStartValue(max(0.0, self._effect.opacity()))
        self._fade.setEndValue(1.0)
        self._fade.start()
        self._timer.start(msec)

    def _fade_out(self) -> None:
        self._fade.stop()
        self._fade.setStartValue(self._effect.opacity())
        self._fade.setEndValue(0.0)
        if self._fade_connected:
            try:
                self._fade.finished.disconnect(self._on_faded)
            except (TypeError, RuntimeError):
                pass
            self._fade_connected = False
        self._fade.finished.connect(self._on_faded)
        self._fade_connected = True
        self._fade.start()

    def _on_faded(self) -> None:
        if self._effect.opacity() <= 0.05:
            self.setVisible(False)
        if self._fade_connected:
            try:
                self._fade.finished.disconnect(self._on_faded)
            except (TypeError, RuntimeError):
                pass
            self._fade_connected = False

    def reposition(self) -> None:
        parent = self.parentWidget()
        if not parent:
            return
        self.adjustSize()
        margin = 26
        bottom = 52
        rtl = self.layoutDirection() == Qt.RightToLeft
        x = margin if rtl else parent.width() - self.width() - margin
        y = parent.height() - self.height() - bottom
        self.move(QPoint(max(margin, x), max(40, y)))
