"""Entry point for ONC Caption Studio."""

from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QApplication

from app.ui.main_window import MainWindow
from app.ui.theme import build_dark_palette


def _preload_bundled_fonts() -> str:
    """Register bundled fonts (including AKbalthom Freedom Plus) before building UI."""
    if getattr(sys, "frozen", False):
        roots = [
            Path(getattr(sys, "_MEIPASS", Path(sys.executable).parent)),
            Path(sys.executable).resolve().parent,
        ]
    else:
        roots = [Path(__file__).resolve().parent]

    loaded_default = "AKbalthom Freedom Plus"
    for root in roots:
        fonts_dir = root / "fonts"
        if fonts_dir.is_dir():
            for fp in sorted(fonts_dir.iterdir()):
                if fp.suffix.lower() in {".ttf", ".otf"}:
                    fid = QFontDatabase.addApplicationFont(str(fp))
                    if fid >= 0:
                        fams = QFontDatabase.applicationFontFamilies(fid)
                        for fam in fams:
                            if "freedom" in fam.lower():
                                loaded_default = fam
    return loaded_default


def main() -> int:
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    app.setPalette(build_dark_palette())
    app.setApplicationName("ONC Caption Studio")
    ui_font_family = _preload_bundled_fonts()
    app.setFont(QFont(ui_font_family, 10))
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
