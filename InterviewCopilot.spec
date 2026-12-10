# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller build spec: onedir Windows bundle.

Build with:
    py -m PyInstaller InterviewCopilot.spec --noconfirm

Output: dist/InterviewCopilot/InterviewCopilot.exe
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules, copy_metadata

ROOT = Path(SPECPATH).resolve()

datas = [
    (str(ROOT / "config" / "locales"), "config/locales"),
    (str(ROOT / "assets"), "assets"),
]
datas += collect_data_files("chromadb")
datas += copy_metadata("chromadb")

hiddenimports = collect_submodules("chromadb")
hiddenimports += collect_submodules("websockets")
hiddenimports += [
    "sqlite3",
    "pydantic",
    "pydantic_settings",
    "PySide6.QtMultimedia",
    "PySide6.QtSvg",
]

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        "tkinter",
        "matplotlib",
        "IPython",
        "jupyter",
        "notebook",
        "pytest",
        "tests",
        "tools",
    ],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="InterviewCopilot",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(ROOT / "assets" / "icon.ico"),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="InterviewCopilot",
)
