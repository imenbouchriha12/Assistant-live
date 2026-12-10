"""Interview Copilot entry point."""

from __future__ import annotations

import logging
import sys

from dotenv import load_dotenv
from PySide6.QtCore import QLockFile, QTimer
from PySide6.QtWidgets import QMessageBox

from app.application import create_application, install_exception_hook
from config import paths
from config.constants import APP_DISPLAY_NAME
from core.logging_setup import setup_logging
from services.container import ServiceContainer
from ui.main_window import MainWindow

logger = logging.getLogger(__name__)


def main() -> int:
    setup_logging()
    env_file = paths.app_dir() / ".env"
    if env_file.exists():
        load_dotenv(env_file)

    app = create_application(sys.argv)
    install_exception_hook()

    lock = QLockFile(str(paths.data_dir() / "interview_copilot.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(150):
        logger.warning("Another instance is already running")
        QMessageBox.information(
            None, APP_DISPLAY_NAME, "Interview Copilot is already running."
        )
        return 0

    try:
        services = ServiceContainer()
        window = MainWindow(services)
        app.aboutToQuit.connect(services.shutdown)
        window.show()

        # ChromaDB loads slowly; warm it off the GUI thread after first paint.
        window._warm_task = services.runner.submit_blocking(  # noqa: SLF001
            services.warm_vector_store
        )
        exit_code = app.exec()
    finally:
        lock.unlock()
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
