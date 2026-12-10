"""Application bootstrap helpers."""

from __future__ import annotations

import logging
import sys
import traceback

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QMessageBox

from config.constants import APP_DISPLAY_NAME, APP_NAME, APP_VERSION, ORG_NAME
from ui import icons
from ui.theme import apply_theme

logger = logging.getLogger(__name__)

_APP_USER_MODEL_ID = "InterviewCopilot.Desktop.1"


def _set_windows_identity() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            _APP_USER_MODEL_ID
        )
    except Exception:  # noqa: BLE001 - cosmetic only
        pass


def create_application(argv: list[str] | None = None) -> QApplication:
    _set_windows_identity()
    app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_DISPLAY_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName(ORG_NAME)
    app.setQuitOnLastWindowClosed(True)
    apply_theme(app)
    app.setWindowIcon(QIcon(icons.logo_pixmap(64)))
    return app


def install_exception_hook() -> None:
    """Log uncaught exceptions instead of letting PySide abort the process."""

    def _hook(exc_type, exc_value, exc_tb) -> None:
        logger.error(
            "Unhandled exception:\n%s",
            "".join(traceback.format_exception(exc_type, exc_value, exc_tb)),
        )
        try:
            QMessageBox.critical(
                None,
                APP_DISPLAY_NAME,
                f"An unexpected error occurred:\n{exc_value}\n\n"
                "Details were written to the application log.",
            )
        except Exception:  # noqa: BLE001 - never fail inside the hook
            pass

    sys.excepthook = _hook
