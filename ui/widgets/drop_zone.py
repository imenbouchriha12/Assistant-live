"""Drag-and-drop file zone for the knowledge page."""

from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDragLeaveEvent, QDropEvent
from PySide6.QtWidgets import QFrame, QLabel, QPushButton, QVBoxLayout

from ui import icons
from ui.theme import COLORS


class DropZone(QFrame):
    files_dropped = Signal(list)
    browse_requested = Signal()

    def __init__(self, tr, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self.setObjectName("DropZone")
        self.setAcceptDrops(True)
        self.setMinimumHeight(150)
        self.setCursor(Qt.PointingHandCursor)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 14, 24, 14)
        layout.setSpacing(6)
        layout.addStretch(1)

        self.icon_label = QLabel()
        self.icon_label.setPixmap(icons.pixmap("upload", COLORS["ACCENT_HOVER"], 30))
        self.icon_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.icon_label, 0, Qt.AlignCenter)

        self.title = QLabel()
        self.title.setObjectName("DropTitle")
        self.title.setAlignment(Qt.AlignCenter)
        layout.addWidget(self.title, 0, Qt.AlignCenter)

        self.hint = QLabel()
        self.hint.setObjectName("DropHint")
        self.hint.setAlignment(Qt.AlignCenter)
        self.hint.setWordWrap(True)
        layout.addWidget(self.hint)

        self.browse_button = QPushButton()
        self.browse_button.setObjectName("Chip")
        self.browse_button.setIcon(icons.icon("folder", COLORS["ACCENT_TEXT"], 14))
        self.browse_button.setCursor(Qt.PointingHandCursor)
        self.browse_button.clicked.connect(self.browse_requested.emit)
        layout.addWidget(self.browse_button, 0, Qt.AlignCenter)
        layout.addStretch(1)

        self.retranslate()

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", "true" if active else "false")
        self.style().unpolish(self)
        self.style().polish(self)

    def _extract_paths(self, urls) -> list[str]:
        return [url.toLocalFile() for url in urls if url.isLocalFile()]

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if self._extract_paths(event.mimeData().urls()):
            event.acceptProposedAction()
            self._set_drag_active(True)
        else:
            event.ignore()

    def dragLeaveEvent(self, event: QDragLeaveEvent) -> None:  # noqa: N802
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self._set_drag_active(False)
        paths = self._extract_paths(event.mimeData().urls())
        if paths:
            event.acceptProposedAction()
            self.files_dropped.emit(paths)
        else:
            event.ignore()

    def retranslate(self) -> None:
        self.title.setText(self._tr.tr("knowledge.drop_title"))
        self.hint.setText(self._tr.tr("knowledge.drop_hint"))
        self.browse_button.setText(self._tr.tr("common.browse"))
