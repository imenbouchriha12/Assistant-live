"""Keyboard shortcut reference dialog."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QVBoxLayout,
    QWidget,
)

from ui.base import primary_button
from ui.theme import COLORS
from ui import icons


class ShortcutDialog(QDialog):
    def __init__(self, parent, tr, entries: list[tuple[str, str]]) -> None:
        super().__init__(parent)
        self._tr = tr
        self.setObjectName("ShortcutDialog")
        self.setWindowTitle(tr.tr("shortcuts.title"))
        self.setModal(True)
        self.setMinimumWidth(520)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 22, 24, 18)
        layout.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(10)
        icon_label = QLabel()
        icon_label.setPixmap(icons.pixmap("keyboard", COLORS["ACCENT_HOVER"], 22))
        header.addWidget(icon_label, 0, Qt.AlignVCenter)
        texts = QVBoxLayout()
        texts.setSpacing(2)
        title = QLabel(tr.tr("shortcuts.title"))
        title.setObjectName("DialogTitle")
        subtitle = QLabel(tr.tr("shortcuts.subtitle"))
        subtitle.setObjectName("Hint")
        subtitle.setWordWrap(True)
        texts.addWidget(title)
        texts.addWidget(subtitle)
        header.addLayout(texts, 1)
        layout.addLayout(header)

        card = QFrame()
        card.setObjectName("Card")
        rows = QVBoxLayout(card)
        rows.setContentsMargins(16, 12, 16, 12)
        rows.setSpacing(0)
        for index, (keys, label) in enumerate(entries):
            row = QWidget()
            row_layout = QHBoxLayout(row)
            row_layout.setContentsMargins(0, 8, 0, 8)
            row_layout.setSpacing(12)
            key_label = QLabel(keys)
            key_label.setObjectName("KeyCap")
            key_label.setAlignment(Qt.AlignCenter)
            row_layout.addWidget(key_label, 0, Qt.AlignVCenter)
            text = QLabel(label)
            text.setObjectName("ShortcutLabel")
            text.setWordWrap(True)
            row_layout.addWidget(text, 1)
            rows.addWidget(row)
            if index < len(entries) - 1:
                line = QFrame()
                line.setObjectName("Divider")
                line.setFixedHeight(1)
                rows.addWidget(line)
        layout.addWidget(card)

        footer = QHBoxLayout()
        footer.addStretch(1)
        close_button = primary_button(tr.tr("common.close"))
        close_button.clicked.connect(self.accept)
        footer.addWidget(close_button)
        layout.addLayout(footer)
