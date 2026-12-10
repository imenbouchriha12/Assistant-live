"""WASAPI loopback capture of the current default Windows output.

Captures exactly what the machine plays (Google Meet, videos, TTS) regardless
of whether the sound goes to speakers, a jack headset, USB or Bluetooth.
The capture is reopened automatically when the default output device changes,
so the user never has to switch devices when plugging a headset.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import uuid
from ctypes import wintypes

import numpy as np
from PySide6.QtCore import QObject, QTimer, Signal

from transcription.audio_utils import resample_linear

logger = logging.getLogger(__name__)

LOOPBACK_DEVICE = "system-output"
TARGET_RATE = 16000
_POLL_MS = 100
_DEVICE_CHECK_MS = 2000
_COINIT_APARTMENTTHREADED = 0x2

_CLSID_MMDEVICE_ENUMERATOR = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_IID_MMDEVICE_ENUMERATOR = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_IID_AUDIO_CLIENT = "{1CB9AD4C-DBFA-4C32-B178-C2F568A703B2}"
_IID_AUDIO_CAPTURE_CLIENT = "{C8ADBD64-E71E-48A0-A4DE-185C395CD317}"

_E_RENDER = 0
_E_CONSOLE = 0
_CLSCTX_ALL = 23
_AUDCLNT_SHAREMODE_SHARED = 0
_AUDCLNT_STREAMFLAGS_LOOPBACK = 0x00020000
_AUDCLNT_BUFFERFLAGS_SILENT = 0x2
_WAVE_FORMAT_PCM = 1
_WAVE_FORMAT_IEEE_FLOAT = 3
_WAVE_FORMAT_EXTENSIBLE = 0xFFFE
_SUBFORMAT_FLOAT_ID = 3


class _LoopbackError(Exception):
    pass


if sys.platform == "win32":
    _ole32 = ctypes.windll.ole32
    _HRESULT = ctypes.c_long

    class _GUID(ctypes.Structure):
        _fields_ = [
            ("Data1", ctypes.c_uint32),
            ("Data2", ctypes.c_ushort),
            ("Data3", ctypes.c_ushort),
            ("Data4", ctypes.c_ubyte * 8),
        ]

    class _WAVEFORMATEX(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("wFormatTag", ctypes.c_ushort),
            ("nChannels", ctypes.c_ushort),
            ("nSamplesPerSec", ctypes.c_uint32),
            ("nAvgBytesPerSec", ctypes.c_uint32),
            ("nBlockAlign", ctypes.c_ushort),
            ("wBitsPerSample", ctypes.c_ushort),
            ("cbSize", ctypes.c_ushort),
        ]

    class _WAVEFORMATEXTENSIBLE(ctypes.Structure):
        _pack_ = 1
        _fields_ = [
            ("Format", _WAVEFORMATEX),
            ("wValidBitsPerSample", ctypes.c_ushort),
            ("dwChannelMask", ctypes.c_uint32),
            ("SubFormat", _GUID),
        ]

    def _guid(text: str) -> "_GUID":
        value = uuid.UUID(text)
        guid = _GUID()
        guid.Data1, guid.Data2, guid.Data3 = (
            value.time_low,
            value.time_mid,
            value.time_hi_version,
        )
        for index, byte in enumerate(value.bytes[8:]):
            guid.Data4[index] = byte
        return guid

    _CLSID_ENUMERATOR = _guid(_CLSID_MMDEVICE_ENUMERATOR)
    _IID_ENUMERATOR = _guid(_IID_MMDEVICE_ENUMERATOR)
    _IID_CLIENT = _guid(_IID_AUDIO_CLIENT)
    _IID_CAPTURE = _guid(_IID_AUDIO_CAPTURE_CLIENT)

    _ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    _ole32.CoInitializeEx.restype = _HRESULT
    _ole32.CoCreateInstance.argtypes = [
        ctypes.POINTER(_GUID),
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(_GUID),
        ctypes.POINTER(ctypes.c_void_p),
    ]
    _ole32.CoCreateInstance.restype = _HRESULT
    _ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]


def _com_call(ptr, index: int, restype, argtypes, *args):
    vtable = ctypes.cast(
        ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))
    ).contents
    func = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtable[index])
    return func(ptr, *args)


def _release(ptr) -> None:
    if ptr:
        try:
            _com_call(ptr, 2, ctypes.c_ulong, [])
        except Exception:  # noqa: BLE001 - best-effort cleanup
            pass


def _check(hr: int, action: str) -> None:
    if hr < 0:
        raise _LoopbackError(f"{action} failed (0x{hr & 0xFFFFFFFF:08X})")


def is_available() -> bool:
    return sys.platform == "win32"


def convert_to_pcm16(
    data: bytes, sample_rate: int, channels: int, is_float: bool, bits: int
) -> bytes:
    """Convert interleaved WAVEFORMAT data to mono S16LE at 16 kHz."""
    if not data or sample_rate <= 0 or channels <= 0:
        return b""
    if is_float and bits == 32:
        usable = len(data) - (len(data) % 4)
        samples = np.frombuffer(data[:usable], dtype="<f4").astype(np.float32)
    elif bits == 16:
        usable = len(data) - (len(data) % 2)
        samples = np.frombuffer(data[:usable], dtype="<i2").astype(np.float32) / 32768.0
    elif bits == 32:
        usable = len(data) - (len(data) % 4)
        samples = (
            np.frombuffer(data[:usable], dtype="<i4").astype(np.float32) / 2147483648.0
        )
    else:  # 24-bit and other exotic formats are not produced by the mixer here
        return b""
    frames = samples.size // channels
    if frames <= 0:
        return b""
    mono = samples[: frames * channels].reshape(frames, channels).mean(axis=1)
    mono = resample_linear(mono, sample_rate, TARGET_RATE)
    if mono.size == 0:
        return b""
    return (np.clip(mono, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


class SystemLoopbackCapture(QObject):
    """Captures the default output device and follows device changes."""

    audio_frame = Signal(bytes)
    failed = Signal(str)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._enumerator = None
        self._device = None
        self._client = None
        self._capture = None
        self._device_id = ""
        self._channels = 2
        self._rate = 48000
        self._bits = 32
        self._is_float = True
        self._block_align = 8
        self._com_owned = False
        self._last_error = ""
        self._running = False

        self._timer = QTimer(self)
        self._timer.setInterval(_POLL_MS)
        self._timer.timeout.connect(self._poll)
        self._device_timer = QTimer(self)
        self._device_timer.setInterval(_DEVICE_CHECK_MS)
        self._device_timer.timeout.connect(self._check_default_device)

    @property
    def is_running(self) -> bool:
        return self._running

    @property
    def last_error(self) -> str:
        return self._last_error

    def start(self) -> bool:
        if sys.platform != "win32":
            self._last_error = "System audio capture is only available on Windows."
            return False
        hr = _ole32.CoInitializeEx(None, _COINIT_APARTMENTTHREADED)
        self._com_owned = hr >= 0
        try:
            self._open()
        except _LoopbackError as exc:
            self._last_error = str(exc)
            logger.warning("Loopback capture failed: %s", exc)
            self._close()
            return False
        self._running = True
        self._timer.start()
        self._device_timer.start()
        logger.info("System loopback capture started (%s Hz)", self._rate)
        return True

    def stop(self) -> None:
        self._timer.stop()
        self._device_timer.stop()
        self._running = False
        self._close()

    # -- COM plumbing ------------------------------------------------------
    def _open(self) -> None:
        ptr = ctypes.c_void_p()
        _check(
            _ole32.CoCreateInstance(
                ctypes.byref(_CLSID_ENUMERATOR),
                None,
                _CLSCTX_ALL,
                ctypes.byref(_IID_ENUMERATOR),
                ctypes.byref(ptr),
            ),
            "Creating the audio device enumerator",
        )
        self._enumerator = ptr

        device = ctypes.c_void_p()
        _check(
            _com_call(
                self._enumerator,
                4,
                _HRESULT,
                [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
                _E_RENDER,
                _E_CONSOLE,
                ctypes.byref(device),
            ),
            "Opening the default output device",
        )
        self._device = device
        self._device_id = self._read_device_id(device)

        client = ctypes.c_void_p()
        _check(
            _com_call(
                device,
                3,
                _HRESULT,
                [
                    ctypes.POINTER(_GUID),
                    ctypes.c_uint32,
                    ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p),
                ],
                ctypes.byref(_IID_CLIENT),
                _CLSCTX_ALL,
                None,
                ctypes.byref(client),
            ),
            "Activating the audio client",
        )
        self._client = client

        mix_ptr = ctypes.POINTER(_WAVEFORMATEX)()
        _check(
            _com_call(
                client,
                8,
                _HRESULT,
                [ctypes.POINTER(ctypes.POINTER(_WAVEFORMATEX))],
                ctypes.byref(mix_ptr),
            ),
            "Reading the output format",
        )
        try:
            size = ctypes.sizeof(_WAVEFORMATEX) + mix_ptr.contents.cbSize
            buffer = ctypes.create_string_buffer(size)
            ctypes.memmove(buffer, mix_ptr, size)
            self._read_format(ctypes.cast(buffer, ctypes.POINTER(_WAVEFORMATEX)))
        finally:
            _ole32.CoTaskMemFree(ctypes.cast(mix_ptr, ctypes.c_void_p))

        fmt = ctypes.cast(buffer, ctypes.POINTER(_WAVEFORMATEX))
        hr = _com_call(
            client,
            3,
            _HRESULT,
            [
                ctypes.c_int,
                ctypes.c_uint32,
                ctypes.c_longlong,
                ctypes.c_longlong,
                ctypes.POINTER(_WAVEFORMATEX),
                ctypes.c_void_p,
            ],
            _AUDCLNT_SHAREMODE_SHARED,
            _AUDCLNT_STREAMFLAGS_LOOPBACK,
            10_000_000,
            0,
            fmt,
            None,
        )
        if hr < 0:
            hr = _com_call(
                client,
                3,
                _HRESULT,
                [
                    ctypes.c_int,
                    ctypes.c_uint32,
                    ctypes.c_longlong,
                    ctypes.c_longlong,
                    ctypes.POINTER(_WAVEFORMATEX),
                    ctypes.c_void_p,
                ],
                _AUDCLNT_SHAREMODE_SHARED,
                _AUDCLNT_STREAMFLAGS_LOOPBACK,
                0,
                0,
                fmt,
                None,
            )
        _check(hr, "Initializing loopback capture")

        capture = ctypes.c_void_p()
        _check(
            _com_call(
                client,
                14,
                _HRESULT,
                [ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.c_void_p)],
                ctypes.byref(_IID_CAPTURE),
                ctypes.byref(capture),
            ),
            "Opening the capture client",
        )
        self._capture = capture
        _check(_com_call(client, 10, _HRESULT, []), "Starting loopback capture")

    def _close(self) -> None:
        if self._client:
            try:
                _com_call(self._client, 11, _HRESULT, [])
            except Exception:  # noqa: BLE001
                pass
        _release(self._capture)
        _release(self._client)
        _release(self._device)
        _release(self._enumerator)
        self._capture = None
        self._client = None
        self._device = None
        self._enumerator = None
        if self._com_owned:
            _ole32.CoUninitialize()
            self._com_owned = False

    @staticmethod
    def _read_device_id(device) -> str:
        value = wintypes.LPWSTR()
        try:
            _check(
                _com_call(
                    device,
                    5,
                    _HRESULT,
                    [ctypes.POINTER(wintypes.LPWSTR)],
                    ctypes.byref(value),
                ),
                "Reading the audio device id",
            )
            return value.value or ""
        finally:
            if value:
                _ole32.CoTaskMemFree(ctypes.cast(value, ctypes.c_void_p))

    def _read_format(self, fmt_ptr) -> None:
        fmt = fmt_ptr.contents
        tag = int(fmt.wFormatTag)
        is_float = tag == _WAVE_FORMAT_IEEE_FLOAT
        if tag == _WAVE_FORMAT_EXTENSIBLE and fmt.cbSize >= 22:
            ext = ctypes.cast(fmt_ptr, ctypes.POINTER(_WAVEFORMATEXTENSIBLE)).contents
            is_float = ext.SubFormat.Data1 == _SUBFORMAT_FLOAT_ID
        self._channels = max(1, int(fmt.nChannels))
        self._rate = max(8000, int(fmt.nSamplesPerSec))
        self._bits = int(fmt.wBitsPerSample)
        self._is_float = is_float
        self._block_align = max(
            1, int(fmt.nBlockAlign) or self._channels * (self._bits // 8)
        )

    # -- capture loop ------------------------------------------------------
    def _poll(self) -> None:
        if not self._capture:
            return
        packets = bytearray()
        try:
            while True:
                pending = ctypes.c_uint32()
                _check(
                    _com_call(
                        self._capture,
                        5,
                        _HRESULT,
                        [ctypes.POINTER(ctypes.c_uint32)],
                        ctypes.byref(pending),
                    ),
                    "Reading the packet size",
                )
                if pending.value == 0:
                    break
                data = ctypes.POINTER(ctypes.c_ubyte)()
                frames = ctypes.c_uint32()
                flags = ctypes.c_uint32()
                position = ctypes.c_uint64()
                timestamp = ctypes.c_uint64()
                _check(
                    _com_call(
                        self._capture,
                        3,
                        _HRESULT,
                        [
                            ctypes.POINTER(ctypes.POINTER(ctypes.c_ubyte)),
                            ctypes.POINTER(ctypes.c_uint32),
                            ctypes.POINTER(ctypes.c_uint32),
                            ctypes.POINTER(ctypes.c_uint64),
                            ctypes.POINTER(ctypes.c_uint64),
                        ],
                        ctypes.byref(data),
                        ctypes.byref(frames),
                        ctypes.byref(flags),
                        ctypes.byref(position),
                        ctypes.byref(timestamp),
                    ),
                    "Reading captured audio",
                )
                try:
                    size = frames.value * self._block_align
                    if flags.value & _AUDCLNT_BUFFERFLAGS_SILENT:
                        packets.extend(b"\x00" * size)
                    elif size and data:
                        packets.extend(ctypes.string_at(data, size))
                finally:
                    _com_call(self._capture, 4, _HRESULT, [ctypes.c_uint32], frames)
        except _LoopbackError as exc:
            logger.warning("Loopback capture interrupted: %s", exc)
            self._restart()
            return

        pcm = convert_to_pcm16(
            bytes(packets), self._rate, self._channels, self._is_float, self._bits
        )
        if pcm:
            self.audio_frame.emit(pcm)

    def _check_default_device(self) -> None:
        if not self._enumerator:
            return
        device = ctypes.c_void_p()
        hr = _com_call(
            self._enumerator,
            4,
            _HRESULT,
            [ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)],
            _E_RENDER,
            _E_CONSOLE,
            ctypes.byref(device),
        )
        if hr < 0:
            return
        try:
            current = self._read_device_id(device)
        except _LoopbackError:
            current = ""
        finally:
            _release(device)
        if current and current != self._device_id:
            logger.info("Default output changed; reopening loopback capture")
            self._restart()

    def _restart(self) -> None:
        self._timer.stop()
        self._close()
        try:
            self._open()
        except _LoopbackError as exc:
            self._last_error = str(exc)
            logger.warning("Loopback restart failed: %s", exc)
            self._running = False
            self._close()
            self.failed.emit(str(exc))
            return
        self._timer.start()
