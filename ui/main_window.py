"""Main application window: sidebar, page stack, status bar, toasts."""

from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QHBoxLayout,
    QMainWindow,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from config.constants import APP_DISPLAY_NAME, COMPACT_BREAKPOINT, SUPPORTED_LANGUAGES
from services.container import ServiceContainer
from ui.base import fade_in
from ui.dialogs.shortcuts import ShortcutDialog
from ui.foreground import foreground_window, is_meet_window
from ui.pages import (
    CopilotPage,
    DashboardPage,
    HistoryPage,
    KnowledgePage,
    PfePage,
    ProfilePage,
    QAPage,
    SettingsPage,
    SimulationPage,
)
from ui.widgets.sidebar import Sidebar
from ui.widgets.status_bar import StatusBar
from ui.widgets.toast import Toast
from ui.widgets.compact_overlay import CompactOverlay

PAGE_KEYS = (
    "dashboard",
    "profile",
    "knowledge",
    "qa",
    "pfe",
    "copilot",
    "simulation",
    "settings",
)
STACK_KEYS = (*PAGE_KEYS, "history")


class MainWindow(QMainWindow):
    def __init__(self, services: ServiceContainer, parent=None) -> None:
        super().__init__(parent)
        self.services = services
        self._tr = services.i18n
        self._compact_active = False
        self._meet_suppressed = False
        self._main_geometry = None

        self.setMinimumSize(1000, 660)
        self.resize(1320, 860)
        self.services.profile.ensure_initial_profile()
        self._build_ui()
        self._connect_signals()
        self._install_shortcuts()
        self._apply_language(self.services.app_settings.language, persist=False)
        self._refresh_status()
        self._center_on_screen()
        self.navigate("dashboard")

    # -- construction ------------------------------------------------------
    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("RootSurface")
        layout = QHBoxLayout(root)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        self.sidebar = Sidebar(self._tr)
        layout.addWidget(self.sidebar, 0)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(0, 0, 0, 0)
        right_layout.setSpacing(0)
        self.stack = QStackedWidget()
        right_layout.addWidget(self.stack, 1)
        self.status = StatusBar(self._tr)
        right_layout.addWidget(self.status, 0)
        layout.addWidget(right, 1)
        self.setCentralWidget(root)

        self.dashboard_page = DashboardPage(self.services, self._tr)
        self.profile_page = ProfilePage(self.services, self._tr)
        self.copilot_page = CopilotPage(self.services, self._tr)
        self.simulation_page = SimulationPage(self.services, self._tr)
        self.qa_page = QAPage(self.services, self._tr)
        self.pfe_page = PfePage(self.services, self._tr)
        self.knowledge_page = KnowledgePage(self.services, self._tr)
        self.history_page = HistoryPage(self.services, self._tr)
        self.settings_page = SettingsPage(self.services, self._tr)
        self.pages = {
            "dashboard": self.dashboard_page,
            "profile": self.profile_page,
            "knowledge": self.knowledge_page,
            "qa": self.qa_page,
            "pfe": self.pfe_page,
            "copilot": self.copilot_page,
            "simulation": self.simulation_page,
            "settings": self.settings_page,
            "history": self.history_page,
        }
        for key in STACK_KEYS:
            self.stack.addWidget(self.pages[key])

        self.toast = Toast(root)

        self.overlay = CompactOverlay(self._tr)
        self.overlay.expand_requested.connect(self._expand_from_overlay)
        self.overlay.mic_requested.connect(self._overlay_toggle_mic)
        self.overlay.set_answer_font_size(
            self.services.app_settings.get_int("overlay.font_size", 13)
        )
        self.overlay.font_size_changed.connect(
            lambda size: self.services.app_settings.set("overlay.font_size", size)
        )

        self._meet_poll = QTimer(self)
        self._meet_poll.setInterval(2000)
        self._meet_poll.timeout.connect(self._poll_foreground)
        self._meet_poll.start()

    def _connect_signals(self) -> None:
        self.sidebar.navigate.connect(self.navigate)
        self.sidebar.language_change_requested.connect(self._change_language)
        self.sidebar.shortcuts_requested.connect(self._show_shortcuts)
        self.settings_page.language_change_requested.connect(self._change_language)
        self.copilot_page.request_page.connect(self.navigate)
        self.history_page.open_session.connect(self._open_session)
        self.history_page.session_deleted.connect(self.copilot_page.handle_session_deleted)
        self.knowledge_page.documents_changed.connect(self._refresh_status)
        self.pfe_page.projects_changed.connect(self._refresh_status)
        self.profile_page.saved.connect(self._refresh_status)
        self.dashboard_page.navigate_requested.connect(self.navigate)
        self.dashboard_page.open_session.connect(self._open_session)
        self.dashboard_page.start_session.connect(self._start_live)
        self.dashboard_page.shortcuts_requested.connect(self._show_shortcuts)
        self.copilot_page.compact_requested.connect(self.enter_compact_mode)
        self.copilot_page.live_question.connect(self.overlay.set_question)
        self.copilot_page.live_answer_delta.connect(self.overlay.append_answer)
        self.copilot_page.live_answer_ready.connect(self.overlay.finish_answer)
        self.copilot_page.listening_changed.connect(self.overlay.set_listening)
        self.services.app_settings.api_key_changed.connect(self._on_api_key_changed)
        for page in self.pages.values():
            page.notify.connect(self._on_notify)

    def _install_shortcuts(self) -> None:
        self._shortcuts = []
        for index, key in enumerate(PAGE_KEYS, start=1):
            shortcut = QShortcut(QKeySequence(f"Ctrl+{index}"), self)
            shortcut.activated.connect(lambda k=key: self.navigate(k))
            self._shortcuts.append(shortcut)
        for sequence, handler in (
            ("Ctrl+N", self._new_session_shortcut),
            ("Ctrl+K", self._focus_search),
            ("Ctrl+P", self._toggle_recording),
            ("Ctrl+S", self._save_current),
            ("Ctrl+Shift+M", self._toggle_compact),
            ("F1", self._show_shortcuts),
            ("Ctrl+,", lambda: self.navigate("settings")),
        ):
            shortcut = QShortcut(QKeySequence(sequence), self)
            shortcut.activated.connect(handler)
            self._shortcuts.append(shortcut)

    def _new_session_shortcut(self) -> None:
        self._start_live()

    def _start_live(self) -> None:
        self.navigate("copilot")
        self.copilot_page.new_session()

    def _focus_search(self) -> None:
        page = self.stack.currentWidget()
        focus = getattr(page, "focus_search", None)
        if callable(focus):
            focus()
            return
        self.navigate("qa")
        self.qa_page.focus_search()

    def _toggle_recording(self) -> None:
        if self.stack.currentWidget() is not self.copilot_page:
            self.navigate("copilot")
        self.copilot_page.toggle_recording()

    def _save_current(self) -> None:
        page = self.stack.currentWidget()
        save = getattr(page, "save_current", None)
        if callable(save):
            save()

    def _show_shortcuts(self) -> None:
        labels = []
        nav_keys = {"qa": "nav.prep", "copilot": "nav.live"}
        for index, key in enumerate(PAGE_KEYS, start=1):
            label_key = nav_keys.get(key, f"nav.{key}")
            labels.append((f"Ctrl+{index}", self._tr.tr(label_key)))
        labels.extend(
            [
                ("Ctrl+N", self._tr.tr("copilot.new_session")),
                ("Ctrl+K", self._tr.tr("shortcuts.focus_search")),
                ("Ctrl+P", self._tr.tr("shortcuts.toggle_record")),
                ("Ctrl+S", self._tr.tr("shortcuts.save")),
                ("Ctrl+Shift+M", self._tr.tr("shortcuts.compact")),
                ("Ctrl+,", self._tr.tr("nav.settings")),
                ("F1", self._tr.tr("shortcuts.help")),
            ]
        )
        dialog = ShortcutDialog(self, self._tr, labels)
        dialog.exec()

    # -- navigation --------------------------------------------------------
    def navigate(self, key: str) -> None:
        page = self.pages.get(key)
        if page is None:
            return
        self.stack.setCurrentWidget(page)
        self.sidebar.set_active("dashboard" if key == "history" else key)
        page.on_shown()
        fade_in(page)
        self.toast.reposition()

    def _open_session(self, session_id: str) -> None:
        self.navigate("copilot")
        self.copilot_page.load_session(session_id)

    # -- language ----------------------------------------------------------
    def _change_language(self, code: str) -> None:
        self._apply_language(code, persist=True)

    def _apply_language(self, code: str, persist: bool) -> None:
        if code not in SUPPORTED_LANGUAGES:
            return
        self._tr.set_language(code)
        if persist:
            self.services.app_settings.set_language(code)
        app = QApplication.instance()
        if app is not None:
            app.setLayoutDirection(Qt.RightToLeft if self._tr.is_rtl else Qt.LeftToRight)
        self.setWindowTitle(APP_DISPLAY_NAME)
        self.sidebar.set_language(code)
        self.sidebar.retranslate()
        for page in self.pages.values():
            page.retranslate()
        self.overlay.retranslate()
        self.status.retranslate()
        self.toast.reposition()

    # -- status ------------------------------------------------------------
    def _refresh_status(self) -> None:
        self.status.set_api_ready(self.services.app_settings.ai_ready)
        try:
            _docs, chunks = self.services.knowledge.stats()
        except Exception:  # noqa: BLE001 - status is best-effort
            chunks = 0
        self.status.set_kb_chunks(chunks)

    def _on_api_key_changed(self, _has_key: bool) -> None:
        self._refresh_status()

    def _on_notify(self, message: str, kind: str) -> None:
        self.toast.show_message(message, kind)

    # -- compact mode ------------------------------------------------------
    def _toggle_compact(self) -> None:
        if self._compact_active:
            self.exit_compact_mode()
        else:
            self.enter_compact_mode()

    def _expand_from_overlay(self) -> None:
        self._meet_suppressed = True
        self.exit_compact_mode()

    def _overlay_toggle_mic(self) -> None:
        self.copilot_page.toggle_recording()

    def enter_compact_mode(self) -> None:
        if self._compact_active:
            return
        self._compact_active = True
        self._main_geometry = self.saveGeometry()
        self.overlay.set_listening(self.copilot_page.is_listening)
        self.overlay.set_exchange(
            self.copilot_page.compact_question,
            self.copilot_page.compact_answer,
        )
        self.hide()
        self.overlay.show_overlay()

    def exit_compact_mode(self) -> None:
        if not self._compact_active:
            return
        self._compact_active = False
        self.overlay.hide()
        if self._main_geometry is not None:
            self.restoreGeometry(self._main_geometry)
            self._main_geometry = None
        self.show()
        self.raise_()
        self.activateWindow()

    def _poll_foreground(self) -> None:
        if self._compact_active or not self.isVisible() or self.isMinimized():
            return
        if QApplication.activeModalWidget() is not None:
            return
        title, exe = foreground_window()
        if is_meet_window(title, exe):
            if not self._meet_suppressed:
                self.enter_compact_mode()
        else:
            self._meet_suppressed = False

    # -- window ------------------------------------------------------------
    def _center_on_screen(self) -> None:
        screen = QApplication.primaryScreen()
        if screen is None:
            return
        frame = self.frameGeometry()
        frame.moveCenter(screen.availableGeometry().center())
        self.move(frame.topLeft())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.sidebar.set_compact(self.width() < COMPACT_BREAKPOINT)
        self.toast.reposition()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.toast.reposition()

    def closeEvent(self, event) -> None:
        self.overlay.hide()
        super().closeEvent(event)
