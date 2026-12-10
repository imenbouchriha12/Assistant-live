"""Small formatting helpers for the UI."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QDateTime, QLocale


def _parse(iso: str) -> datetime | None:
    if not iso:
        return None
    try:
        return datetime.fromisoformat(iso)
    except ValueError:
        return None


def format_time(iso: str) -> str:
    value = _parse(iso)
    if value is None:
        return ""
    local = value.astimezone() if value.tzinfo else value
    return local.strftime("%H:%M")


def format_datetime(iso: str, language: str = "en") -> str:
    value = _parse(iso)
    if value is None:
        return ""
    local = value.astimezone() if value.tzinfo else value
    try:
        qdt = QDateTime(local)
        text = QLocale(language).toString(qdt, QLocale.ShortFormat)
        return text or local.strftime("%Y-%m-%d %H:%M")
    except Exception:  # noqa: BLE001
        return local.strftime("%Y-%m-%d %H:%M")


def format_seconds(seconds: float) -> str:
    total = max(0, int(seconds))
    return f"{total // 60:02d}:{total % 60:02d}"


def format_size(num_bytes: int) -> str:
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit in ("B", "KB") else f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} GB"
