"""Punto de entrada de KaiProof — jhonX-tech."""

from __future__ import annotations

import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from core.models import APP_VERSION
from ui.main_window import MainWindow, resolve_asset_path


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("KaiProof")
    app.setOrganizationName("jhonX-tech")
    app.setApplicationVersion(APP_VERSION)

    icon_path = resolve_asset_path("assets/kaiproof_logo.png")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
