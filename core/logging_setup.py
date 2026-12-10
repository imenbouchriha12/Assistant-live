"""Logging bootstrap: rotating file logs plus console output."""

from __future__ import annotations

import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from config import paths

_CONFIGURED = False


def setup_logging(level: str | None = None) -> logging.Logger:
    """Configure root logging once; all module loggers flow into it."""
    global _CONFIGURED
    root = logging.getLogger()
    if _CONFIGURED:
        return logging.getLogger("interview_copilot")

    level_name = (level or os.environ.get("INTERVIEW_COPILOT_LOG_LEVEL", "INFO")).upper()
    log_level = getattr(logging, level_name, logging.INFO)
    root.setLevel(log_level)

    formatter = logging.Formatter(
        "%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    console = logging.StreamHandler(sys.stderr)
    console.setFormatter(formatter)
    root.addHandler(console)

    try:
        file_handler = RotatingFileHandler(
            paths.logs_dir() / "app.log",
            maxBytes=2 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setFormatter(formatter)
        root.addHandler(file_handler)
    except OSError as exc:  # pragma: no cover - disk issues
        print(f"Warning: file logging disabled ({exc})", file=sys.stderr)

    for noisy in ("httpx", "httpcore", "chromadb", "urllib3", "PIL", "asyncio"):
        logging.getLogger(noisy).setLevel(logging.WARNING)

    _CONFIGURED = True
    logging.getLogger("interview_copilot").debug(
        "Logging initialised at %s (%s)", level_name, paths.logs_dir()
    )
    return logging.getLogger("interview_copilot")


def get_logger(name: str) -> logging.Logger:
    return logging.getLogger(name)
