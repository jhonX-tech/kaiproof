"""Diálogo Acerca de KaiProof con información del programa, calibración y firma jhonX-tech."""

from __future__ import annotations

import json
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QDialog, QLabel, QPushButton, QTextBrowser, QVBoxLayout

from core.models import APP_VERSION
from editor.font_matcher import CALIBRATION_PATH
from ui.i18n import tr
from ui.theme import ORANGE_TEXT


class AboutDialog(QDialog):
    """Muestra versión, licencia, capacidades, métricas de calibración y firma jhonX-tech."""

    def __init__(
        self,
        logo_pixmap: QPixmap,
        notices_path: Path | None = None,
        lang: str = "es",
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(tr(lang, "about_title"))
        self.resize(520, 560)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 18)
        layout.setSpacing(10)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(
            logo_pixmap.scaled(
                76, 76, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        logo_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(logo_lbl)

        title = QLabel(f"KaiProof v{APP_VERSION}")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet("font-size: 20px; font-weight: 800;")
        layout.addWidget(title)

        sig = QLabel(tr(lang, "about_sig"))
        sig.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sig.setStyleSheet(f"color: {ORANGE_TEXT}; font-size: 12px; font-weight: 700;")
        layout.addWidget(sig)

        cal_text = "—"
        if CALIBRATION_PATH.is_file():
            try:
                cal = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
                cal_text = (
                    f"{cal.get('fonts_evaluated', 0)} · "
                    f"Top-1: {cal.get('val_top1', 0) * 100:.2f} % · "
                    f"Top-3: {cal.get('val_top3', 0) * 100:.1f} %"
                )
            except Exception:
                pass

        info = QTextBrowser()
        info.setReadOnly(True)
        info.setHtml(
            f"""
            <p>{tr(lang, "about_intro")}</p>
            <ul>
              <li>{tr(lang, "about_formats")}</li>
              <li>{tr(lang, "about_audit")}</li>
              <li>{tr(lang, "about_editor")}</li>
              <li>{tr(lang, "about_cal", info=cal_text)}</li>
            </ul>
            <p><i>{tr(lang, "about_note")}</i></p>
            """
        )
        layout.addWidget(info, stretch=1)

        if notices_path is not None and notices_path.is_file():
            lbl_n = QLabel(tr(lang, "about_notices", name=notices_path.name))
            lbl_n.setStyleSheet("font-size: 11px;")
            lbl_n.setAlignment(Qt.AlignmentFlag.AlignCenter)
            layout.addWidget(lbl_n)

        btn_close = QPushButton(tr(lang, "btn_close"), self)
        btn_close.setProperty("accent", "primary")
        btn_close.setFixedWidth(110)
        btn_close.clicked.connect(self.close)
        layout.addWidget(btn_close, alignment=Qt.AlignmentFlag.AlignRight)
