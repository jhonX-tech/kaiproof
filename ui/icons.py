"""Iconos vectoriales nítidos dibujados con QPainter (sin emojis ni dependencias extra)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

from ui.theme import ORANGE, RED_ACCENT, TEXT_PRIMARY


def make_crown_pixmap(size: int = 28) -> QPixmap:
    """Corona icónica de 3 puntas jhonX-tech con corte geométrico en naranja/rojo."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)

    # Fondo angular oscuro con borde naranja
    bg = QPainterPath()
    bg.moveTo(size * 0.14, 0)
    bg.lineTo(size, 0)
    bg.lineTo(size * 0.86, size)
    bg.lineTo(0, size)
    bg.closeSubpath()
    p.fillPath(bg, QColor("#18181d"))

    # Trazo de corona de 3 puntas
    crown = QPainterPath()
    crown.moveTo(size * 0.18, size * 0.72)
    crown.lineTo(size * 0.15, size * 0.30)
    crown.lineTo(size * 0.37, size * 0.50)
    crown.lineTo(size * 0.50, size * 0.22)
    crown.lineTo(size * 0.63, size * 0.50)
    crown.lineTo(size * 0.85, size * 0.30)
    crown.lineTo(size * 0.82, size * 0.72)
    crown.closeSubpath()
    p.fillPath(crown, QColor(ORANGE))

    p.setPen(QPen(QColor(RED_ACCENT), max(1.5, size * 0.06)))
    p.drawLine(QPointF(size * 0.20, size * 0.80), QPointF(size * 0.80, size * 0.80))
    p.end()
    return pm


def make_icon(kind: str, color: str = TEXT_PRIMARY, size: int = 18) -> QIcon:
    """Genera un QIcon vectorial minimalista para botones de la barra de herramientas."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor(color), 1.7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    p.setPen(pen)

    if kind == "open":
        path = QPainterPath()
        path.moveTo(2, 5)
        path.lineTo(7, 5)
        path.lineTo(9, 7)
        path.lineTo(16, 7)
        path.lineTo(16, 14)
        path.lineTo(2, 14)
        path.closeSubpath()
        p.drawPath(path)
    elif kind == "zone":
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.drawRect(QRectF(3, 3, 12, 12))
    elif kind == "diff":
        p.drawRect(QRectF(2.5, 3, 5.5, 12))
        p.drawRect(QRectF(10, 3, 5.5, 12))
    elif kind == "edit":
        p.drawLine(QPointF(4, 14), QPointF(13, 5))
        p.drawLine(QPointF(11, 3), QPointF(15, 7))
        p.drawLine(QPointF(3, 15), QPointF(7, 14))
    elif kind == "stop":
        p.setBrush(QColor(RED_ACCENT))
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(4, 4, 10, 10), 2, 2)
    elif kind == "save":
        p.drawRoundedRect(QRectF(3, 3, 12, 12), 1.5, 1.5)
        p.drawRect(QRectF(6, 3, 6, 4))
        p.drawRect(QRectF(5, 10, 8, 5))
    elif kind == "export":
        p.drawLine(QPointF(9, 12), QPointF(9, 3))
        p.drawLine(QPointF(5.5, 6.5), QPointF(9, 3))
        p.drawLine(QPointF(12.5, 6.5), QPointF(9, 3))
        p.drawLine(QPointF(3, 14), QPointF(15, 14))
    elif kind == "fit":
        for x0, y0, dx, dy in [(3, 3, 3, 3), (15, 3, -3, 3), (3, 15, 3, -3), (15, 15, -3, -3)]:
            p.drawLine(QPointF(x0, y0), QPointF(x0 + dx, y0))
            p.drawLine(QPointF(x0, y0), QPointF(x0, y0 + dy))
    elif kind == "meta":
        p.drawEllipse(QRectF(3, 3, 12, 12))
        p.drawLine(QPointF(9, 8), QPointF(9, 12.5))
        p.drawPoint(QPointF(9, 5.8))
    elif kind == "search":
        p.drawEllipse(QRectF(3, 3, 8.5, 8.5))
        p.drawLine(QPointF(10.5, 10.5), QPointF(15, 15))
    elif kind == "trash":
        p.drawLine(QPointF(3, 5), QPointF(15, 5))
        p.drawRect(QRectF(5, 5, 8, 10))
        p.drawLine(QPointF(7, 3), QPointF(11, 3))

    p.end()
    return QIcon(pm)
