"""Filesystem locations for app data, logs and bundled resources."""

from __future__ import annotations

import os
import sys
from pathlib import Path


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def project_root() -> Path:
    return Path(__file__).resolve().parent.parent


def app_dir() -> Path:
    """Directory of the executable (frozen) or the project root (source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return project_root()


def data_dir() -> Path:
    override = os.environ.get("INTERVIEW_COPILOT_DATA_DIR")
    if override:
        path = Path(override)
    elif sys.platform == "win32":
        base = os.environ.get("APPDATA") or str(Path.home())
        path = Path(base) / "InterviewCopilot"
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / "InterviewCopilot"
    else:
        base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
        path = Path(base) / "interview-copilot"
    path.mkdir(parents=True, exist_ok=True)
    return path


def logs_dir() -> Path:
    path = data_dir() / "logs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def knowledge_dir() -> Path:
    path = data_dir() / "chroma"
    path.mkdir(parents=True, exist_ok=True)
    return path


def recordings_dir() -> Path:
    path = data_dir() / "recordings"
    path.mkdir(parents=True, exist_ok=True)
    return path


def database_file() -> Path:
    return data_dir() / "interview_copilot.db"


def settings_file() -> Path:
    return data_dir() / "settings.json"


def secrets_file() -> Path:
    return data_dir() / "secrets.json"


def resource_path(*parts: str) -> Path:
    """Resolve a read-only bundled resource, both in dev and PyInstaller builds."""
    base = Path(getattr(sys, "_MEIPASS", project_root()))
    return base.joinpath(*parts)


def locale_dir() -> Path:
    return resource_path("config", "locales")
