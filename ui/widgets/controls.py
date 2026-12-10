"""Custom animated toggle switch."""

from __future__ import annotations

from PySide6.QtCore import QEasingCurve, QPointF, QPropertyAnimation, QRectF, QSize, Qt, Property
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QSizePolicy

from ui.theme import COLORS


class ToggleSwitch(QAbstractButton):
    def __init__(self, text: str = "", parent=None) -> None:
        super().__init__(parent)
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setText(text)
        self._offset = 0.0
        self._anim = QPropertyAnimation(self, b"offset", self)
        self._anim.setDuration(140)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
        self.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        self.toggled.connect(self._animate)

    def _get_offset(self) -> float:
        return self._offset

    def _set_offset(self, value: float) -> None:
        self._offset = value
        self.update()

    offset = Property(float, _get_offset, _set_offset)

    def _animate(self, checked: bool) -> None:
        self._anim.stop()
        self._anim.setStartValue(self._offset)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def sizeHint(self) -> QSize:
        metrics = self.fontMetrics()
        text_width = metrics.horizontalAdvance(self.text()) if self.text() else 0
        spacing = 10 if text_width else 0
        return QSize(38 + spacing + text_width, 26)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        height = 22
        width = 38
        top = (self.height() - height) / 2
        rtl = self.layoutDirection() == Qt.RightToLeft
        x = (self.width() - width - (self.fontMetrics().horizontalAdvance(self.text()) + 10 if self.text() else 0)) if rtl else 0
        x = max(0, x)

        track_rect = QRectF(x, top, width, height)
        track_color = QColor(COLORS["ACCENT"]) if self.isChecked() else QColor("#2A3244")
        painter.setPen(Qt.NoPen)
        painter.setBrush(track_color)
        painter.drawRoundedRect(track_rect, height / 2, height / 2)

        knob = height - 6
        progress = self._offset
        knob_x = track_rect.left() + 3 + (width - knob - 6) * (progress if not rtl else progress)
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(knob_x, top + 3, knob, knob))

        if self.text():
            painter.setPen(QPen(QColor(COLORS["TEXT_SOFT"])))
            text_rect = QRectF(
                x + width + 10 if not rtl else 0,
                0,
                self.width() - width - 10,
                self.height(),
            )
            flags = int(Qt.AlignVCenter | (Qt.AlignLeft if not rtl else Qt.AlignRight))
            painter.drawText(text_rect, flags, self.text())
        painter.end()
