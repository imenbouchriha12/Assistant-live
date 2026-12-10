"""Render the application logo to assets/icon.png and assets/icon.ico."""

from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication  # noqa: E402

from ui import icons  # noqa: E402


def main() -> int:
    app = QApplication([])  # noqa: F841 - required for QPixmap
    assets = ROOT / "assets"
    assets.mkdir(exist_ok=True)
    # logo_pixmap multiplies by the device pixel ratio (1.0 offscreen).
    pixmap = icons.logo_pixmap(256)
    png = assets / "icon.png"
    ico = assets / "icon.ico"
    if not pixmap.save(str(png), "PNG"):
        raise SystemExit("Failed to write icon.png")
    if not pixmap.save(str(ico), "ICO"):
        raise SystemExit("Failed to write icon.ico")
    print(f"Wrote {png.relative_to(ROOT)} ({pixmap.width()}x{pixmap.height()} device px)")
    print(f"Wrote {ico.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
