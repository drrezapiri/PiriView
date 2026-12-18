"""Load the supplied PiriView splash artwork without altering the source image."""

from __future__ import annotations

from pathlib import Path
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap


SPLASH_NAME = "piriview_splash_original.png"


def splash_asset_path() -> Path | None:
    roots = []
    bundle = getattr(sys, "_MEIPASS", "")
    if bundle:
        roots.extend((Path(bundle) / "piriview" / "assets", Path(bundle) / "assets"))
    roots.append(Path(__file__).resolve().parent.parent / "assets")
    executable = Path(getattr(sys, "executable", "") or ".")
    roots.append(executable.resolve().parent / "assets")
    for root in roots:
        path = root / SPLASH_NAME
        if path.is_file():
            return path
    return None


def splash_pixmap(screen) -> QPixmap:
    path = splash_asset_path()
    source = QPixmap(str(path)) if path is not None else QPixmap()
    if source.isNull():
        raise RuntimeError("The PiriView splash artwork is missing or could not be loaded.")
    if screen is None:
        return source
    available = screen.availableGeometry()
    width = max(1, min(source.width(), 1000, int(available.width() * 0.8)))
    height = max(1, min(source.height(), 750, int(available.height() * 0.8)))
    return source.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
