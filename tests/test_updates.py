"""GitHub release checks, installer download and version ordering."""

from __future__ import annotations

import asyncio

import httpx

from services.update_service import UpdateInfo, UpdateService, is_newer, version_tuple

_RELEASE = {
    "tag_name": "v1.1.0",
    "html_url": "https://github.com/imenbouchriha12/Assistant-live/releases/tag/v1.1.0",
    "body": "Notes",
    "assets": [
        {
            "name": "InterviewCopilot-Windows-x64.zip",
            "browser_download_url": "https://example.com/bundle.zip",
            "size": 10,
        },
        {
            "name": "InterviewCopilot-Setup.exe",
            "browser_download_url": "https://example.com/InterviewCopilot-Setup.exe",
            "size": 1234,
        },
    ],
}


def _service(payload, current="1.0.0") -> UpdateService:
    transport = httpx.MockTransport(lambda request: httpx.Response(200, json=payload))
    return UpdateService(current_version=current, transport=transport)


def test_version_ordering():
    assert version_tuple("v1.2.3") == (1, 2, 3)
    assert version_tuple("1.1") == (1, 1)
    assert version_tuple("bad") == (0,)
    assert is_newer("v1.1.0", "1.0.0")
    assert is_newer("1.10.0", "1.9.9")
    assert not is_newer("v1.0.0", "1.0.0")
    assert not is_newer("v0.9.9", "1.0.0")


def test_check_selects_setup_asset():
    info = asyncio.run(_service(_RELEASE).check())
    assert info == UpdateInfo(
        version="1.1.0",
        installer_url="https://example.com/InterviewCopilot-Setup.exe",
        release_url=_RELEASE["html_url"],
        size=1234,
        notes="Notes",
    )


def test_check_returns_none_when_up_to_date():
    payload = {"tag_name": "v1.0.0", "assets": _RELEASE["assets"]}
    assert asyncio.run(_service(payload).check()) is None


def test_check_returns_none_without_installer_asset():
    payload = {
        "tag_name": "v1.1.0",
        "assets": [{"name": "bundle.zip", "browser_download_url": "https://x/y.zip"}],
    }
    assert asyncio.run(_service(payload).check()) is None


def test_download_streams_installer(tmp_path):
    content = b"setup-bytes" * 100

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == "https://example.com/InterviewCopilot-Setup.exe"
        return httpx.Response(200, content=content)

    service = UpdateService(transport=httpx.MockTransport(handler))
    info = UpdateInfo(
        version="1.1.0",
        installer_url="https://example.com/InterviewCopilot-Setup.exe",
        release_url="",
        size=len(content),
    )
    path = asyncio.run(service.download(info, target_dir=tmp_path))
    assert path == tmp_path / "InterviewCopilot-Setup.exe"
    assert path.read_bytes() == content
    assert not list(tmp_path.glob("*.part"))


def test_download_rejects_truncated_installer(tmp_path):
    info = UpdateInfo(
        version="1.1.0",
        installer_url="https://example.com/InterviewCopilot-Setup.exe",
        release_url="",
        size=999,
    )
    service = UpdateService(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(200, content=b"short")
        )
    )
    try:
        asyncio.run(service.download(info, target_dir=tmp_path))
    except RuntimeError as exc:
        assert "Incomplete download" in str(exc)
    else:  # pragma: no cover - the assertion above must fail first
        raise AssertionError("truncated download was accepted")
    assert not list(tmp_path.iterdir())
