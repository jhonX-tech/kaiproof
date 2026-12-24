"""Diálogo comparativo de metadatos e historial de conversiones PNG."""

from __future__ import annotations

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from core.models import MetadataComparison, PngMetadata


class MetadataDialog(QDialog):
    """Muestra las diferencias de metadatos (iCCP, sRGB, gAMA/cHRM, EXIF) y conversiones."""

    def __init__(
        self,
        orig_meta: PngMetadata,
        corr_meta: PngMetadata,
        comparison: MetadataComparison,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("Comparación de metadatos PNG")
        self.resize(640, 380)

        layout = QVBoxLayout(self)

        summary = QLabel(
            f"Espacio de color activo: {comparison.active_color_space} | "
            f"Estado concluyente: {'No (No concluyente)' if comparison.inconclusive else 'Sí'}"
        )
        layout.addWidget(summary)

        table = QTableWidget(0, 3, self)
        table.setHorizontalHeaderLabels(["Campo", "Original", "Corregida"])
        table.horizontalHeader().setStretchLastSection(True)

        rows = list(comparison.differences)
        if not rows:
            rows.append(("Metadatos de color y orientación", "Sin discrepancias", "Sin discrepancias"))
        if orig_meta.conversions or corr_meta.conversions:
            rows.append(
                (
                    "Conversiones al cargar",
                    "; ".join(orig_meta.conversions) or "Ninguna",
                    "; ".join(corr_meta.conversions) or "Ninguna",
                )
            )

        for campo, val_o, val_c in rows:
            r = table.rowCount()
            table.insertRow(r)
            table.setItem(r, 0, QTableWidgetItem(campo))
            table.setItem(r, 1, QTableWidgetItem(val_o))
            table.setItem(r, 2, QTableWidgetItem(val_c))

        layout.addWidget(table)

        if comparison.warnings:
            warn_lbl = QLabel("Avisos:\n• " + "\n• ".join(comparison.warnings))
            warn_lbl.setWordWrap(True)
            layout.addWidget(warn_lbl)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close, self)
        buttons.rejected.connect(self.close)
        buttons.accepted.connect(self.close)
        layout.addWidget(buttons)
