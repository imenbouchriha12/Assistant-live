"""Bottom status bar: API state, knowledge stats, version."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel

from config.constants import APP_VERSION
from ui import icons
from ui.theme import COLORS


class StatusBar(QFrame):
    def __init__(self, tr, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._api_ready = False
        self._chunks = 0
        self.setObjectName("StatusBar")
        self.setFixedHeight(34)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(8)

        self.dot = QLabel()
        self.dot.setObjectName("StatusDot")
        self.dot.setProperty("state", "warn")
        layout.addWidget(self.dot, 0, Qt.AlignVCenter)

        self.api_label = QLabel()
        self.api_label.setObjectName("StatusText")
        layout.addWidget(self.api_label, 0, Qt.AlignVCenter)

        layout.addStretch(1)

        self.kb_icon = QLabel()
        self.kb_icon.setPixmap(icons.pixmap("book", COLORS["FAINT"], 14))
        layout.addWidget(self.kb_icon, 0, Qt.AlignVCenter)
        self.kb_label = QLabel()
        self.kb_label.setObjectName("StatusMeta")
        layout.addWidget(self.kb_label, 0, Qt.AlignVCenter)

        version = QLabel(f"v{APP_VERSION}")
        version.setObjectName("StatusMeta")
        version.setContentsMargins(14, 0, 0, 0)
        layout.addWidget(version, 0, Qt.AlignVCenter)

        self.retranslate()

    def set_api_ready(self, ready: bool) -> None:
        self._api_ready = ready
        self.dot.setProperty("state", "ok" if ready else "warn")
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)
        self.api_label.setText(
            self._tr.tr("status.api_ready" if ready else "status.api_missing")
        )

    def set_kb_chunks(self, chunks: int) -> None:
        self._chunks = max(0, int(chunks))
        self.kb_label.setText(self._tr.tr("status.kb", chunks=self._chunks))

    def retranslate(self) -> None:
        self.api_label.setText(
            self._tr.tr("status.api_ready" if self._api_ready else "status.api_missing")
        )
        self.kb_label.setText(self._tr.tr("status.kb", chunks=self._chunks))
        self.kb_label.setToolTip(self._tr.tr("status.kb_tooltip"))
