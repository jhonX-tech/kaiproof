"""Punto de entrada de KaiProof v0.2 — jhonX-tech."""

from __future__ import annotations

import sys

from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication

from ui.main_window import MainWindow, resolve_asset_path


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("KaiProof")
    app.setOrganizationName("jhonX-tech")
    app.setApplicationVersion("0.2.0")

    icon_path = resolve_asset_path("assets/kaiproof_logo.png")
    if icon_path.is_file():
        app.setWindowIcon(QIcon(str(icon_path)))

    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
