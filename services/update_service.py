"""Check GitHub Releases, download the installer and run it silently."""

from __future__ import annotations

import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import httpx

from config import paths
from config.constants import APP_VERSION

logger = logging.getLogger(__name__)

UPDATE_API_URL = (
    "https://api.github.com/repos/imenbouchriha12/Assistant-live/releases/latest"
)
SETUP_PREFIX = "InterviewCopilot-Setup"
SETUP_SUFFIX = ".exe"


@dataclass(frozen=True)
class UpdateInfo:
    version: str
    installer_url: str
    release_url: str
    size: int
    notes: str = ""


def version_tuple(value: str) -> tuple[int, ...]:
    """``v1.2.3`` -> ``(1, 2, 3)``; non-numeric suffixes are ignored."""
    cleaned = value.strip().lstrip("vV")
    parts: list[int] = []
    for chunk in cleaned.split("."):
        digits = "".join(ch for ch in chunk if ch.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts) or (0,)


def is_newer(remote: str, current: str = APP_VERSION) -> bool:
    remote_parts = version_tuple(remote)
    current_parts = version_tuple(current)
    width = max(len(remote_parts), len(current_parts))
    remote_parts += (0,) * (width - len(remote_parts))
    current_parts += (0,) * (width - len(current_parts))
    return remote_parts > current_parts


class UpdateService:
    """Manual, GitHub-hosted updates for the packaged Windows application."""

    def __init__(
        self,
        current_version: str = APP_VERSION,
        api_url: str = UPDATE_API_URL,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.current_version = current_version
        self.api_url = api_url
        self._transport = transport
        self._timeout = timeout

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._transport,
            timeout=self._timeout,
            headers={
                "User-Agent": f"InterviewCopilot/{self.current_version}",
                "Accept": "application/vnd.github+json",
            },
            follow_redirects=True,
        )

    async def check(self) -> UpdateInfo | None:
        """Return the latest release when it is newer than this build."""
        async with self._client() as client:
            response = await client.get(self.api_url)
            response.raise_for_status()
            data = response.json()
        tag = str(data.get("tag_name") or "")
        if not tag or not is_newer(tag, self.current_version):
            return None
        installer = None
        for asset in data.get("assets") or []:
            name = str(asset.get("name") or "")
            url = str(asset.get("browser_download_url") or "")
            if (
                name.startswith(SETUP_PREFIX)
                and name.endswith(SETUP_SUFFIX)
                and url
            ):
                installer = asset
                break
        if installer is None:
            logger.warning("Release %s has no installer asset", tag)
            return None
        return UpdateInfo(
            version=tag.lstrip("vV"),
            installer_url=str(installer.get("browser_download_url") or ""),
            release_url=str(data.get("html_url") or ""),
            size=int(installer.get("size") or 0),
            notes=str(data.get("body") or ""),
        )

    async def download(self, info: UpdateInfo, target_dir: Path | None = None) -> Path:
        """Stream the installer to disk and return its local path."""
        folder = target_dir or (paths.data_dir() / "updates")
        folder.mkdir(parents=True, exist_ok=True)
        name = Path(info.installer_url).name or f"{SETUP_PREFIX}-{info.version}.exe"
        if not name.endswith(SETUP_SUFFIX):
            name = f"{SETUP_PREFIX}-{info.version}.exe"
        target = folder / name
        partial = target.with_suffix(target.suffix + ".part")
        written = 0
        try:
            async with self._client() as client:
                async with client.stream("GET", info.installer_url) as response:
                    response.raise_for_status()
                    with partial.open("wb") as handle:
                        async for chunk in response.aiter_bytes(1024 * 256):
                            handle.write(chunk)
                            written += len(chunk)
            if info.size and written != info.size:
                raise RuntimeError(
                    f"Incomplete download: {written} of {info.size} bytes"
                )
            partial.replace(target)
        except Exception:
            partial.unlink(missing_ok=True)
            raise
        return target

    def install(self, installer: Path) -> None:
        """Run the Inno Setup installer silently; it relaunches the app."""
        flags = [
            "/VERYSILENT",
            "/SUPPRESSMSGBOXES",
            "/NORESTART",
            "/CLOSEAPPLICATIONS",
        ]
        kwargs: dict = {"close_fds": True}
        if sys.platform == "win32":
            kwargs["creationflags"] = 0x00000008  # DETACHED_PROCESS
        subprocess.Popen([str(installer), *flags], **kwargs)
        logger.info("Update installer started: %s", installer)
