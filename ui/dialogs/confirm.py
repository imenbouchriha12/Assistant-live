"""Confirmation dialog with destructive-action styling."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout


class ConfirmDialog(QDialog):
    def __init__(
        self,
        parent,
        title: str,
        message: str,
        accept_text: str,
        cancel_text: str,
        danger: bool = True,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 20)
        layout.setSpacing(10)

        heading = QLabel(title)
        heading.setObjectName("EmptyTitle")
        heading.setWordWrap(True)
        layout.addWidget(heading)

        body = QLabel(message)
        body.setObjectName("Muted")
        body.setWordWrap(True)
        layout.addWidget(body)
        layout.addSpacing(8)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addStretch(1)
        cancel = QPushButton(cancel_text)
        cancel.setObjectName("Ghost")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        accept = QPushButton(accept_text)
        accept.setObjectName("Danger" if danger else "Primary")
        accept.setCursor(Qt.PointingHandCursor)
        accept.setDefault(True)
        accept.clicked.connect(self.accept)
        buttons.addWidget(accept)
        layout.addLayout(buttons)

    @classmethod
    def ask(
        cls,
        parent,
        title: str,
        message: str,
        accept_text: str,
        cancel_text: str,
        danger: bool = True,
    ) -> bool:
        dialog = cls(parent, title, message, accept_text, cancel_text, danger)
        return dialog.exec() == QDialog.Accepted
