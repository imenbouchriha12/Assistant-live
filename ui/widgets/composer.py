"""Auto-growing composer with Enter-to-send."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QKeyEvent, QTextCursor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
)

from ui import icons


class _Input(QPlainTextEdit):
    submitted = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() in (Qt.Key_Return, Qt.Key_Enter) and not (
            event.modifiers() & Qt.ShiftModifier
        ):
            self.submitted.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class Composer(QFrame):
    submitted = Signal(str)

    def __init__(self, tr, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._busy = False
        self.setObjectName("Composer")

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 10, 10)
        layout.setSpacing(8)

        self.edit = _Input()
        self.edit.setObjectName("ComposerEdit")
        self.edit.setFrameShape(QFrame.NoFrame)
        self.edit.setTabChangesFocus(True)
        self.edit.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.edit.setFixedHeight(46)
        self.edit.setMaximumHeight(132)
        self.edit.textChanged.connect(self._resize_to_content)
        self.edit.submitted.connect(self._submit)
        layout.addWidget(self.edit, 1)

        self.send_button = QPushButton()
        self.send_button.setObjectName("SendButton")
        self.send_button.setFixedSize(38, 38)
        self.send_button.setCursor(Qt.PointingHandCursor)
        self.send_button.setIcon(icons.icon("send", "#FFFFFF", 17))
        self.send_button.setIconSize(QSize(17, 17))
        self.send_button.clicked.connect(self._submit)
        layout.addWidget(self.send_button, 0, Qt.AlignBottom)

        self.retranslate()

    def _submit(self) -> None:
        if self._busy:
            return
        text = self.edit.toPlainText().strip()
        if not text:
            return
        self.edit.clear()
        self.submitted.emit(text)

    def _resize_to_content(self) -> None:
        lines = max(1, self.edit.blockCount())
        doc_height = lines * self.edit.fontMetrics().lineSpacing() + 10
        height = int(max(46, min(120, doc_height)))
        if height != self.edit.height():
            self.edit.setFixedHeight(height)
            self.updateGeometry()

    def sizeHint(self) -> QSize:  # noqa: N802
        margins = self.layout().contentsMargins()
        inner = max(self.edit.height(), self.send_button.height())
        return QSize(super().sizeHint().width(), inner + margins.top() + margins.bottom())

    def set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.send_button.setEnabled(not busy)

    def set_text(self, text: str) -> None:
        self.edit.setPlainText(text)
        cursor = self.edit.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        self.edit.setTextCursor(cursor)

    def insert_text(self, text: str) -> None:
        current = self.edit.toPlainText().strip()
        self.set_text(f"{current}\n{text}" if current else text)
        self.edit.setFocus()

    def focus(self) -> None:
        self.edit.setFocus()

    def retranslate(self) -> None:
        self.edit.setPlaceholderText(self._tr.tr("copilot.placeholder"))
        self.send_button.setToolTip(self._tr.tr("copilot.send"))
