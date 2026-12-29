"""Renderizado del mapa de diferencias con colores, tramas y etiquetas (sin Qt)."""

from __future__ import annotations

from typing import Sequence

import numpy as np
from PIL import Image, ImageDraw

from core.models import PixelCategory, ZoneRect


def render_category_map_rgba(
    category_map: np.ndarray,
    base_rgba: np.ndarray | None = None,
) -> np.ndarray:
    """Genera una imagen RGBA uint8 del mapa de diferencias con tramas por categoría (por bandas)."""
    h, w = category_map.shape
    out = np.empty((h, w, 4), dtype=np.uint8)
    xx = np.arange(w, dtype=np.int32)[None, :]
    strip_h = 512

    for y0 in range(0, h, strip_h):
        y1 = min(h, y0 + strip_h)
        cat_s = category_map[y0:y1]
        out_s = out[y0:y1]

        if base_rgba is not None:
            # Atenuar en bandas para evitar temporales gigantes en imágenes de 80 MP
            out_s[:, :, :3] = base_rgba[y0:y1, :, :3] // 3
            out_s[:, :, 3] = 255
        else:
            out_s[:, :] = (24, 24, 28, 255)

        if not np.any(cat_s):
            continue

        yy = np.arange(y0, y1, dtype=np.int32)[:, None]

        # 1. Dentro, > T: Verde con trama diagonal '/'
        m_in_gt = cat_s == PixelCategory.IN_ZONE_GT_T
        if np.any(m_in_gt):
            stripe = ((xx + yy) % 6) < 2
            out_s[m_in_gt] = (34, 197, 94, 255)
            out_s[m_in_gt & stripe] = (21, 128, 61, 255)

        # 2. Fuera, > T: Rojo con trama diagonal '\'
        m_out_gt = cat_s == PixelCategory.OUT_ZONE_GT_T
        if np.any(m_out_gt):
            stripe = ((xx - yy) % 6) < 2
            out_s[m_out_gt] = (239, 68, 68, 255)
            out_s[m_out_gt & stripe] = (153, 27, 27, 255)

        # 3. Fuera, 1..T: Amarillo con rayas horizontales
        m_out_le = cat_s == PixelCategory.OUT_ZONE_LE_T
        if np.any(m_out_le):
            rayas = (yy % 4) < 2
            out_s[m_out_le] = (250, 204, 21, 255)
            out_s[m_out_le & rayas] = (133, 77, 14, 255)

        # 4. Dentro, 1..T: Amarillo con puntos
        m_in_le = cat_s == PixelCategory.IN_ZONE_LE_T
        if np.any(m_in_le):
            puntos = ((xx % 4) == 0) & ((yy % 4) == 0)
            out_s[m_in_le] = (250, 204, 21, 255)
            out_s[m_in_le & puntos] = (113, 63, 18, 255)

    return out


def render_annotated_diff_png(
    category_map: np.ndarray,
    zones: Sequence[ZoneRect],
    base_rgba: np.ndarray | None = None,
) -> Image.Image:
    """Renderiza el mapa de diferencias como PIL.Image RGBA con bordes y etiquetas de zonas."""
    arr = render_category_map_rgba(category_map, base_rgba=base_rgba)
    img = Image.fromarray(arr, mode="RGBA")
    draw = ImageDraw.Draw(img, "RGBA")

    for idx, z in enumerate(zones):
        # Rectángulo semiabierto [x0, x1) x [y0, y1) -> coordenadas inclusivas para Draw.rectangle
        draw.rectangle(
            [(z.x0, z.y0), (z.x1 - 1, z.y1 - 1)],
            outline=(34, 197, 94, 230),
            width=2,
        )
        tag = f"Z{idx + 1}" + (f": {z.label}" if z.label else "")
        tx = min(z.x0 + 3, max(0, img.width - 40))
        ty = min(z.y0 + 3, max(0, img.height - 16))
        draw.rectangle([(tx - 2, ty - 1), (tx + len(tag) * 6 + 2, ty + 12)], fill=(15, 23, 42, 200))
        draw.text((tx, ty), tag, fill=(134, 239, 172, 255))

    return img
