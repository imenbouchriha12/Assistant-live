"""Compact overlay mode and Google Meet foreground detection."""

from __future__ import annotations

import httpx
from PySide6.QtWidgets import QApplication

from services.container import ServiceContainer
from ui.foreground import is_meet_window
from ui.main_window import MainWindow
from ui.widgets.compact_overlay import _CAMERA_MARGIN

_CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"


def _services(tmp_path) -> ServiceContainer:
    container = ServiceContainer(
        settings_path=tmp_path / "settings.json",
        secrets_path=tmp_path / "secrets.json",
        db_path=tmp_path / "app.db",
        kb_dir=tmp_path / "chroma",
        transport=httpx.MockTransport(lambda request: httpx.Response(500)),
    )
    container.app_settings.set_api_key("sk-test-ui")
    return container


def test_is_meet_window_matches_browser_meetings_only():
    assert is_meet_window("Meet - abc-defg-hij - Google Chrome", _CHROME)
    assert is_meet_window("Google Meet", "msedge.exe")
    assert not is_meet_window("Meet - abc-defg-hij", r"C:\Apps\slack.exe")
    assert not is_meet_window("Inbox - Gmail", _CHROME)
    assert not is_meet_window("", _CHROME)


def test_compact_mode_toggles_and_mirrors_live_exchange(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    try:
        window.show()
        qapp.processEvents()

        window.enter_compact_mode()
        qapp.processEvents()
        assert window._compact_active  # noqa: SLF001 - assertion only
        assert not window.isVisible()
        assert window.overlay.isVisible()

        page = window.copilot_page
        page.live_question.emit("Tell me about yourself.")
        page.live_answer_delta.emit("I am a ")
        page.live_answer_delta.emit("software engineer.")
        page.live_answer_ready.emit("I am a software engineer.")
        qapp.processEvents()
        assert window.overlay.question.text() == "Tell me about yourself."
        assert window.overlay.answer.toPlainText() == "I am a software engineer."

        window.overlay.expand_requested.emit()
        qapp.processEvents()
        assert not window._compact_active  # noqa: SLF001
        assert window.isVisible()
        assert not window.overlay.isVisible()
        assert window._meet_suppressed  # noqa: SLF001
    finally:
        window.close()
        services.shutdown()


def test_overlay_opens_under_the_camera_and_recenters(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    try:
        window.enter_compact_mode()
        qapp.processEvents()
        area = QApplication.primaryScreen().availableGeometry()
        overlay = window.overlay
        assert abs(overlay.y() - (area.top() + _CAMERA_MARGIN)) <= 2
        assert abs(overlay.x() + overlay.width() // 2 - area.center().x()) <= 2

        overlay.move(area.left() + 5, area.bottom() - overlay.height() - 5)
        overlay.recenter_button.click()
        qapp.processEvents()
        assert abs(overlay.y() - (area.top() + _CAMERA_MARGIN)) <= 2
        assert abs(overlay.x() + overlay.width() // 2 - area.center().x()) <= 2
    finally:
        window.close()
        services.shutdown()


def test_overlay_font_size_is_persisted_and_clamped(qapp, tmp_path):
    services = _services(tmp_path)
    services.app_settings.set("overlay.font_size", 17)
    window = MainWindow(services)
    try:
        overlay = window.overlay
        assert overlay.answer_font_size == 17
        assert overlay.answer.font().pointSize() == 17

        overlay.set_answer_font_size(99)
        assert overlay.answer_font_size == 22
        assert overlay.answer.font().pointSize() == 22
        assert services.app_settings.get_int("overlay.font_size") == 22

        overlay._nudge_font(-1)  # noqa: SLF001 - shortcut handler
        assert overlay.answer_font_size == 21
    finally:
        window.close()
        services.shutdown()


def test_overlay_scroll_buttons_move_one_line(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    try:
        window.enter_compact_mode()
        overlay = window.overlay
        overlay.set_exchange("Why this role?", " ".join(f"word{i}" for i in range(400)))
        qapp.processEvents()
        bar = overlay.answer.verticalScrollBar()
        step = bar.singleStep()
        assert step == overlay.answer.fontMetrics().height()
        assert bar.maximum() > step * 3

        bar.setValue(0)
        overlay.scroll_down_button.click()
        assert bar.value() == step
        overlay.scroll_down_button.click()
        assert bar.value() == 2 * step
        overlay.scroll_up_button.click()
        assert bar.value() == step
    finally:
        window.close()
        services.shutdown()


def test_overlay_keeps_reading_position_while_answer_streams(qapp, tmp_path):
    services = _services(tmp_path)
    window = MainWindow(services)
    try:
        window.enter_compact_mode()
        overlay = window.overlay
        overlay.set_exchange("Question?", " ".join(f"word{i}" for i in range(400)))
        qapp.processEvents()
        bar = overlay.answer.verticalScrollBar()
        assert bar.maximum() > 0
        assert bar.value() >= bar.maximum() - 4

        overlay.append_answer(" Extra words keep streaming in at the end.")
        qapp.processEvents()
        assert bar.value() >= bar.maximum() - 4

        bar.setValue(0)
        overlay.append_answer(" More words arrive while the user re-reads.")
        qapp.processEvents()
        assert bar.value() == 0
    finally:
        window.close()
        services.shutdown()


def test_foreground_poll_auto_enters_compact_on_meet(qapp, tmp_path, monkeypatch):
    services = _services(tmp_path)
    window = MainWindow(services)
    meet = ("Meet - abc-defg-hij - Google Chrome", _CHROME)
    try:
        window.show()
        qapp.processEvents()
        monkeypatch.setattr("ui.main_window.foreground_window", lambda: meet)

        window._poll_foreground()  # noqa: SLF001
        qapp.processEvents()
        assert window._compact_active  # noqa: SLF001

        window._expand_from_overlay()  # noqa: SLF001
        qapp.processEvents()
        window._poll_foreground()  # noqa: SLF001
        assert not window._compact_active  # noqa: SLF001

        monkeypatch.setattr(
            "ui.main_window.foreground_window", lambda: ("Editor", "code.exe")
        )
        window._poll_foreground()  # noqa: SLF001
        monkeypatch.setattr("ui.main_window.foreground_window", lambda: meet)
        window._poll_foreground()  # noqa: SLF001
        assert window._compact_active  # noqa: SLF001
    finally:
        window.close()
        services.shutdown()
