"""Visor gráfico con zoom/desplazamiento sincronizados y dibujo de zonas rectangulares."""

from __future__ import annotations

from typing import Optional, Sequence

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QImage, QPainter, QPen, QPixmap, QWheelEvent
from PySide6.QtWidgets import (
    QGraphicsPixmapItem,
    QGraphicsRectItem,
    QGraphicsScene,
    QGraphicsSimpleTextItem,
    QGraphicsView,
)

from core.models import DiffRegion, ZoneRect


def ndarray_rgba_to_qimage(arr: np.ndarray) -> QImage:
    """Convierte un arreglo RGBA uint8 (H, W, 4) a QImage independiente en memoria."""
    h, w, ch = arr.shape
    assert ch == 4
    contiguous = np.ascontiguousarray(arr, dtype=np.uint8)
    qimg = QImage(contiguous.data, w, h, w * 4, QImage.Format.Format_RGBA8888)
    return qimg.copy()


class ImageViewport(QGraphicsView):
    """Visor de imagen con soporte de sincronización, dibujo de zonas y resaltado de regiones."""

    zoom_changed = Signal(float)
    scroll_changed = Signal(int, int)
    zone_drawn = Signal(object)  # ZoneRect

    def __init__(self, allow_zone_drawing: bool = False, parent=None) -> None:
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)

        self._pixmap_item = QGraphicsPixmapItem()
        self._scene.addItem(self._pixmap_item)

        self._overlay_items: list = []
        self._highlight_item: Optional[QGraphicsRectItem] = None

        self._image_width = 0
        self._image_height = 0
        self._zoom_factor = 1.0
        self._syncing = False

        self._allow_zone_drawing = allow_zone_drawing
        self._draw_mode = False
        self._drag_start: Optional[QPointF] = None
        self._rubber_band_item: Optional[QGraphicsRectItem] = None

        self.horizontalScrollBar().valueChanged.connect(self._on_scroll)
        self.verticalScrollBar().valueChanged.connect(self._on_scroll)

    def set_draw_mode(self, enabled: bool) -> None:
        self._draw_mode = enabled and self._allow_zone_drawing
        if self._draw_mode:
            self.setDragMode(QGraphicsView.DragMode.NoDrag)
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            if self._rubber_band_item is not None:
                self._scene.removeItem(self._rubber_band_item)
                self._rubber_band_item = None
            self._drag_start = None
            self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
            self.unsetCursor()

    def set_image(self, rgba: Optional[np.ndarray]) -> None:
        if rgba is None or rgba.size == 0:
            self._pixmap_item.setPixmap(QPixmap())
            self._image_width = 0
            self._image_height = 0
            self._scene.setSceneRect(QRectF())
            return
        qimg = ndarray_rgba_to_qimage(rgba)
        self._pixmap_item.setPixmap(QPixmap.fromImage(qimg))
        self._image_height, self._image_width = rgba.shape[:2]
        self._scene.setSceneRect(0, 0, self._image_width, self._image_height)

    def set_zones(
        self,
        zones: Sequence[ZoneRect],
        show_labels: bool = True,
        selected_index: Optional[int] = None,
    ) -> None:
        for item in self._overlay_items:
            self._scene.removeItem(item)
        self._overlay_items.clear()

        pen_normal = QPen(QColor(34, 197, 94, 190), 1.6)
        pen_normal.setCosmetic(True)
        brush_normal = QBrush(QColor(34, 197, 94, 28), Qt.BrushStyle.BDiagPattern)

        pen_selected = QPen(QColor(249, 115, 22, 255), 2.5)
        pen_selected.setCosmetic(True)
        brush_selected = QBrush(QColor(249, 115, 22, 48))

        for idx, z in enumerate(zones):
            is_sel = selected_index is not None and idx == selected_index
            pen = pen_selected if is_sel else pen_normal
            brush = brush_selected if is_sel else brush_normal
            rect_item = self._scene.addRect(
                QRectF(z.x0, z.y0, z.width, z.height),
                pen,
                brush,
            )
            rect_item.setZValue(12 if is_sel else 10)
            self._overlay_items.append(rect_item)

            if show_labels or is_sel:
                label_text = f"Z{idx + 1}" + (f" ({z.label})" if z.label else "")
                text_item = QGraphicsSimpleTextItem(label_text)
                text_item.setBrush(QBrush(QColor("#fed7aa" if is_sel else "#bbf7d0")))
                ty = z.y0 - 18 if z.y0 >= 20 else z.y0 + 2
                text_item.setPos(z.x0, ty)
                text_item.setZValue(13)
                text_item.setFlag(text_item.GraphicsItemFlag.ItemIgnoresTransformations, True)
                self._scene.addItem(text_item)
                self._overlay_items.append(text_item)

    def highlight_region(self, region: Optional[DiffRegion]) -> None:
        if self._highlight_item is not None:
            self._scene.removeItem(self._highlight_item)
            self._highlight_item = None
        if region is None:
            return
        pen = QPen(QColor(56, 189, 248, 255), 3)
        pen.setCosmetic(True)
        self._highlight_item = self._scene.addRect(
            QRectF(region.x0, region.y0, region.x1 - region.x0, region.y1 - region.y0),
            pen,
            QBrush(Qt.BrushStyle.NoBrush),
        )
        self._highlight_item.setZValue(20)
        self.centerOn(
            (region.x0 + region.x1) / 2.0,
            (region.y0 + region.y1) / 2.0,
        )

    def set_zoom(self, factor: float) -> None:
        factor = max(0.05, min(32.0, factor))
        if abs(factor - self._zoom_factor) < 1e-4:
            return
        self._zoom_factor = factor
        self.resetTransform()
        self.scale(factor, factor)
        if not self._syncing:
            self.zoom_changed.emit(factor)

    def sync_zoom(self, factor: float) -> None:
        self._syncing = True
        try:
            self.set_zoom(factor)
        finally:
            self._syncing = False

    def sync_scroll(self, h_val: int, v_val: int) -> None:
        self._syncing = True
        try:
            self.horizontalScrollBar().setValue(h_val)
            self.verticalScrollBar().setValue(v_val)
        finally:
            self._syncing = False

    def _on_scroll(self) -> None:
        if not self._syncing:
            self.scroll_changed.emit(
                self.horizontalScrollBar().value(),
                self.verticalScrollBar().value(),
            )

    def fitInView(self, rect, aspectRatioMode=Qt.AspectRatioMode.IgnoreAspectRatio) -> None:
        super().fitInView(rect, aspectRatioMode)
        self._zoom_factor = max(0.05, min(32.0, self.transform().m11()))

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self.set_zoom(self._zoom_factor * 1.15)
        elif delta < 0:
            self.set_zoom(self._zoom_factor / 1.15)
        event.accept()

    def mousePressEvent(self, event) -> None:
        if self._draw_mode and event.button() == Qt.MouseButton.LeftButton and self._image_width > 0:
            pos = self.mapToScene(event.pos())
            x = max(0, min(self._image_width - 1, int(pos.x())))
            y = max(0, min(self._image_height - 1, int(pos.y())))
            self._drag_start = QPointF(x, y)
            pen = QPen(QColor(34, 197, 94), 2, Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            self._rubber_band_item = self._scene.addRect(QRectF(x, y, 1, 1), pen)
            self._rubber_band_item.setZValue(30)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._draw_mode and self._drag_start is not None and self._rubber_band_item is not None:
            pos = self.mapToScene(event.pos())
            cx = max(0, min(self._image_width, int(round(pos.x()))))
            cy = max(0, min(self._image_height, int(round(pos.y()))))
            x0 = min(int(self._drag_start.x()), cx)
            y0 = min(int(self._drag_start.y()), cy)
            x1 = max(int(self._drag_start.x()), cx)
            y1 = max(int(self._drag_start.y()), cy)
            self._rubber_band_item.setRect(QRectF(x0, y0, max(1, x1 - x0), max(1, y1 - y0)))
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if self._draw_mode and self._drag_start is not None and event.button() == Qt.MouseButton.LeftButton:
            pos = self.mapToScene(event.pos())
            cx = max(0, min(self._image_width, int(round(pos.x()))))
            cy = max(0, min(self._image_height, int(round(pos.y()))))
            x0 = min(int(self._drag_start.x()), cx)
            y0 = min(int(self._drag_start.y()), cy)
            x1 = max(int(self._drag_start.x()), cx)
            y1 = max(int(self._drag_start.y()), cy)

            if self._rubber_band_item is not None:
                self._scene.removeItem(self._rubber_band_item)
                self._rubber_band_item = None
            self._drag_start = None

            if x1 > x0 and y1 > y0:
                self.zone_drawn.emit(ZoneRect(x0=x0, y0=y0, x1=x1, y1=y1))
            event.accept()
            return
        super().mouseReleaseEvent(event)
