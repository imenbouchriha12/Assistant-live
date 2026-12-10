"""Navigation sidebar with responsive compact mode."""

from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from config.constants import (
    APP_VERSION,
    LANGUAGE_LABELS,
    SIDEBAR_COMPACT_WIDTH,
    SIDEBAR_EXPANDED_WIDTH,
    SUPPORTED_LANGUAGES,
)
from ui import icons
from ui.base import divider
from ui.theme import COLORS

NAV_GROUPS = (
    (
        "nav.group_workspace",
        (
            ("dashboard", "grid", "nav.dashboard", "Ctrl+1"),
            ("profile", "user", "nav.profile", "Ctrl+2"),
        ),
    ),
    (
        "nav.group_interview",
        (
            ("knowledge", "book", "nav.knowledge", "Ctrl+3"),
            ("qa", "target", "nav.prep", "Ctrl+4"),
            ("pfe", "graduation", "nav.pfe", "Ctrl+5"),
            ("copilot", "mic", "nav.live", "Ctrl+6"),
            ("simulation", "sparkles", "nav.simulation", "Ctrl+7"),
        ),
    ),
    (
        "nav.group_system",
        (("settings", "settings", "nav.settings", "Ctrl+8"),),
    ),
)

NAV_ITEMS = tuple(
    (key, icon_name, label_key, shortcut)
    for _section, items in NAV_GROUPS
    for key, icon_name, label_key, shortcut in items
)


class Sidebar(QFrame):
    navigate = Signal(str)
    language_change_requested = Signal(str)
    shortcuts_requested = Signal()

    def __init__(self, tr, parent=None) -> None:
        super().__init__(parent)
        self._tr = tr
        self._compact = False
        self._buttons: dict[str, QToolButton] = {}
        self._section_labels: list[QLabel] = []
        self._active_key = "dashboard"
        self._loading_language = False

        self.setObjectName("Sidebar")
        self.setFixedWidth(SIDEBAR_EXPANDED_WIDTH)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(14, 18, 14, 14)
        self._layout.setSpacing(6)

        self._build_header()
        self._layout.addSpacing(14)
        self._build_nav()
        self._layout.addStretch(1)
        self._build_footer()
        self.retranslate()

    # -- construction ------------------------------------------------------
    def _build_header(self) -> None:
        self.header = QWidget()
        row = QHBoxLayout(self.header)
        row.setContentsMargins(2, 0, 2, 0)
        row.setSpacing(10)

        self.logo = QLabel()
        self.logo.setPixmap(icons.logo_pixmap(38))
        self.logo.setFixedSize(38, 38)
        row.addWidget(self.logo, 0, Qt.AlignTop)

        self._header_text = QWidget()
        texts = QVBoxLayout(self._header_text)
        texts.setContentsMargins(0, 1, 0, 0)
        texts.setSpacing(1)
        self.title = QLabel("Interview Copilot")
        self.title.setObjectName("LogoTitle")
        self.tagline = QLabel()
        self.tagline.setObjectName("LogoSubtitle")
        texts.addWidget(self.title)
        texts.addWidget(self.tagline)
        row.addWidget(self._header_text, 1)
        self._layout.addWidget(self.header)

    def _build_nav(self) -> None:
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        for section_index, (section_key, items) in enumerate(NAV_GROUPS):
            section = QLabel()
            section.setObjectName("NavSection")
            section.setProperty("sectionKey", section_key)
            self._layout.addSpacing(8 if section_index else 2)
            self._layout.addWidget(section)
            self._section_labels.append(section)
            for key, icon_name, _label_key, _shortcut in items:
                button = QToolButton()
                button.setObjectName("NavButton")
                button.setCheckable(True)
                button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
                button.setIcon(icons.icon(icon_name, COLORS["TEXT_SOFT"], 20))
                button.setIconSize(QSize(20, 20))
                button.setCursor(Qt.PointingHandCursor)
                button.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
                button.setMinimumHeight(40)
                button.clicked.connect(lambda _checked=False, k=key: self.navigate.emit(k))
                self._group.addButton(button)
                self._buttons[key] = button
                self._layout.addWidget(button)
        self._buttons["dashboard"].setChecked(True)

    def _build_footer(self) -> None:
        self._layout.addWidget(divider())
        self._layout.addSpacing(4)

        row = QHBoxLayout()
        row.setContentsMargins(4, 0, 0, 0)
        row.setSpacing(6)
        self.globe = QLabel()
        self.globe.setPixmap(icons.pixmap("globe", COLORS["MUTED"], 16))
        row.addWidget(self.globe, 0, Qt.AlignVCenter)
        self.shortcuts_button = QToolButton()
        self.shortcuts_button.setObjectName("IconButton")
        self.shortcuts_button.setIcon(icons.icon("keyboard", COLORS["MUTED"], 15))
        self.shortcuts_button.setIconSize(QSize(15, 15))
        self.shortcuts_button.setCursor(Qt.PointingHandCursor)
        self.shortcuts_button.clicked.connect(self.shortcuts_requested.emit)
        row.addWidget(self.shortcuts_button, 0, Qt.AlignVCenter)
        self.language_combo = QComboBox()
        self.language_combo.setObjectName("LangCombo")
        self.language_combo.setCursor(Qt.PointingHandCursor)
        for code in SUPPORTED_LANGUAGES:
            self.language_combo.addItem(code.upper(), code)
        self.language_combo.setFixedWidth(62 if not self._compact else 48)
        self.language_combo.currentIndexChanged.connect(self._on_language_changed)
        row.addWidget(self.language_combo, 1)
        self._layout.addLayout(row)

        self._layout.addSpacing(6)
        self.version = QLabel()
        self.version.setObjectName("VersionLabel")
        self._layout.addWidget(self.version)

    # -- behaviour ---------------------------------------------------------
    def _on_language_changed(self, _index: int) -> None:
        if self._loading_language:
            return
        code = self.language_combo.currentData()
        if code:
            self.language_change_requested.emit(code)

    def set_language(self, code: str) -> None:
        index = self.language_combo.findData(code)
        if index < 0:
            return
        self._loading_language = True
        self.language_combo.setCurrentIndex(index)
        self._loading_language = False

    def set_active(self, key: str) -> None:
        if key not in self._buttons:
            return
        self._active_key = key
        button = self._buttons[key]
        if not button.isChecked():
            button.setChecked(True)
        for nav_key, nav_button in self._buttons.items():
            color = (
                COLORS["ACCENT_HOVER"] if nav_key == key else COLORS["TEXT_SOFT"]
            )
            icon_name = next(
                name for nav, name, _label, _shortcut in NAV_ITEMS if nav == nav_key
            )
            nav_button.setIcon(icons.icon(icon_name, color, 20))

    def set_compact(self, compact: bool) -> None:
        if compact == self._compact:
            return
        self._compact = compact
        self.setFixedWidth(SIDEBAR_COMPACT_WIDTH if compact else SIDEBAR_EXPANDED_WIDTH)
        self._header_text.setVisible(not compact)
        self.version.setVisible(not compact)
        self.globe.setVisible(not compact)
        self.shortcuts_button.setVisible(not compact)
        for section in self._section_labels:
            section.setVisible(not compact)
        self.language_combo.setFixedWidth(48 if compact else 62)
        self._layout.setContentsMargins(12 if compact else 14, 18, 12 if compact else 14, 14)
        for button in self._buttons.values():
            button.setToolButtonStyle(
                Qt.ToolButtonIconOnly if compact else Qt.ToolButtonTextBesideIcon
            )
            button.setProperty("compact", "true" if compact else "false")
            button.style().unpolish(button)
            button.style().polish(button)
        self.set_language(self._tr.language)

    def retranslate(self) -> None:
        self.tagline.setText(self._tr.tr("app.tagline"))
        for section in self._section_labels:
            section.setText(self._tr.tr(str(section.property("sectionKey"))))
        for key, _icon, label_key, shortcut in NAV_ITEMS:
            text = self._tr.tr(label_key)
            button = self._buttons[key]
            button.setText(text)
            button.setToolTip(f"{text}   ({shortcut})")
        self.shortcuts_button.setToolTip(self._tr.tr("shortcuts.open"))
        self.language_combo.setToolTip(self._tr.tr("sidebar.language_tooltip"))
        self.set_active(self._active_key)
        for index in range(self.language_combo.count()):
            code = self.language_combo.itemData(index)
            self.language_combo.setItemText(index, code.upper())
            self.language_combo.setItemData(index, LANGUAGE_LABELS.get(code, code), Qt.ToolTipRole)
        self.version.setText(self._tr.tr("sidebar.version", version=APP_VERSION))
        self.version.setToolTip(f"{self._tr.tr('sidebar.version', version=APP_VERSION)}")
