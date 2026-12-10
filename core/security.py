"""Encrypted local storage for secrets (API keys).

On Windows, values are protected with DPAPI (bound to the current user via
``CryptProtectData``). On other platforms a Fernet key file is used with
restricted permissions. The plaintext key is never written to disk.
"""

from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import sys
import threading
from ctypes import wintypes
from pathlib import Path

from config import paths

logger = logging.getLogger(__name__)


def mask_secret(value: str | None) -> str:
    if not value:
        return ""
    value = value.strip()
    if len(value) <= 8:
        return "••••"
    return f"{value[:4]}…{value[-4:]}"


class SecretStoreError(RuntimeError):
    pass


class _WindowsDPAPI:
    """Minimal ctypes binding for the DPAPI round-trip."""

    def __init__(self) -> None:
        from ctypes import POINTER, c_char, c_void_p

        self._crypt32 = ctypes.WinDLL("crypt32.dll", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32.dll", use_last_error=True)

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [("cbData", wintypes.DWORD), ("pbData", POINTER(c_char))]

        self._blob_type = DATA_BLOB
        self._crypt32.CryptProtectData.argtypes = [
            POINTER(DATA_BLOB),
            wintypes.LPCWSTR,
            POINTER(DATA_BLOB),
            c_void_p,
            c_void_p,
            wintypes.DWORD,
            POINTER(DATA_BLOB),
        ]
        self._crypt32.CryptProtectData.restype = wintypes.BOOL
        self._crypt32.CryptUnprotectData.argtypes = [
            POINTER(DATA_BLOB),
            POINTER(wintypes.LPWSTR),
            POINTER(DATA_BLOB),
            c_void_p,
            c_void_p,
            wintypes.DWORD,
            POINTER(DATA_BLOB),
        ]
        self._crypt32.CryptUnprotectData.restype = wintypes.BOOL
        self._kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        self._kernel32.LocalFree.restype = wintypes.HLOCAL

    def _blob(self, data: bytes):
        blob = self._blob_type()
        blob.cbData = len(data)
        buffer = ctypes.create_string_buffer(data, len(data))
        blob.pbData = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_char))
        return blob, buffer

    def _free(self, blob) -> None:
        if blob.pbData:
            self._kernel32.LocalFree(blob.pbData)

    def protect(self, data: bytes, entropy: bytes) -> bytes:
        from ctypes import byref

        blob_in, _buffer_in = self._blob(data)
        entropy_blob, _buffer_e = self._blob(entropy) if entropy else (None, None)
        blob_out = self._blob_type()
        ok = self._crypt32.CryptProtectData(
            byref(blob_in), None, byref(entropy_blob) if entropy_blob else None,
            None, None, 0, byref(blob_out),
        )
        if not ok:
            raise SecretStoreError(f"DPAPI protect failed: {ctypes.get_last_error()}")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            self._free(blob_out)

    def unprotect(self, data: bytes, entropy: bytes) -> bytes:
        from ctypes import byref

        blob_in, _buffer_in = self._blob(data)
        entropy_blob, _buffer_e = self._blob(entropy) if entropy else (None, None)
        blob_out = self._blob_type()
        ok = self._crypt32.CryptUnprotectData(
            byref(blob_in), None, byref(entropy_blob) if entropy_blob else None,
            None, None, 0, byref(blob_out),
        )
        if not ok:
            raise SecretStoreError(f"DPAPI unprotect failed: {ctypes.get_last_error()}")
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            self._free(blob_out)


class _FernetCipher:
    def __init__(self, key_path: Path) -> None:
        from cryptography.fernet import Fernet

        self._key_path = key_path
        if key_path.exists():
            key = key_path.read_bytes().strip()
        else:
            key = Fernet.generate_key()
            key_path.parent.mkdir(parents=True, exist_ok=True)
            key_path.write_bytes(key)
            try:
                os.chmod(key_path, 0o600)
            except OSError:
                pass
        self._fernet = Fernet(key)

    def protect(self, data: bytes, entropy: bytes) -> bytes:  # noqa: ARG002
        return self._fernet.encrypt(data)

    def unprotect(self, data: bytes, entropy: bytes) -> bytes:  # noqa: ARG002
        return self._fernet.decrypt(data)


def _build_cipher():
    if sys.platform == "win32":
        try:
            return _WindowsDPAPI()
        except (OSError, AttributeError) as exc:  # pragma: no cover - Windows only
            logger.warning("DPAPI unavailable, falling back to Fernet: %s", exc)
    return _FernetCipher(paths.data_dir() / "secret.key")


class SecretStore:
    """Encrypted per-name secret storage backed by a single JSON file."""

    ENTROPY = b"InterviewCopilot/v1"

    def __init__(self, path: Path | None = None) -> None:
        self._path = path or paths.secrets_file()
        self._lock = threading.RLock()
        self._cipher = _build_cipher()
        self._cache: dict[str, str] = {}
        self._loaded = False

    def _load(self) -> None:
        if self._loaded:
            return
        if self._path.exists():
            try:
                raw = json.loads(self._path.read_text(encoding="utf-8"))
                for name, token in raw.items():
                    try:
                        self._cache[name] = self._cipher.unprotect(
                            base64.b64decode(token), self.ENTROPY
                        ).decode("utf-8")
                    except Exception:  # noqa: BLE001 - corrupt entry shouldn't kill startup
                        logger.warning("Discarding unreadable secret %r", name)
            except (OSError, ValueError) as exc:
                logger.error("Could not read secret store: %s", exc)
        self._loaded = True

    def _persist(self) -> None:
        payload = {
            name: base64.b64encode(self._cipher.protect(value.encode("utf-8"), self.ENTROPY)).decode("ascii")
            for name, value in self._cache.items()
        }
        tmp = self._path.with_suffix(".json.tmp")
        self._path.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        os.replace(tmp, self._path)

    def set_secret(self, name: str, value: str | None) -> None:
        with self._lock:
            self._load()
            if value:
                self._cache[name] = value
            else:
                self._cache.pop(name, None)
            self._persist()

    def get_secret(self, name: str) -> str | None:
        with self._lock:
            self._load()
            return self._cache.get(name)

    def delete_secret(self, name: str) -> None:
        self.set_secret(name, None)

    def has_secret(self, name: str) -> bool:
        return bool(self.get_secret(name))

    def resolve(self, name: str, env_var: str) -> str | None:
        """Stored secret wins; environment variable is the fallback."""
        return self.get_secret(name) or os.environ.get(env_var) or None
