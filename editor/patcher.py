"""Parcheo no destructivo e inteligente de texto con caché de fondo y control de grosor."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from editor.font_matcher import estimate_stroke_extra_px, fit_font_size_to_height
from editor.text_detect import analyze_region_style, extract_glyph_mask


def prepare_erased_background(
    orig_rgba: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    bg_rgba: Optional[tuple[int, int, int, int]] = None,
    use_inpaint: bool = True,
) -> tuple[np.ndarray, int, float]:
    """Prepara una copia con el texto original borrado (para edición en vivo instantánea).

    Devuelve (imagen_fondo_limpia, glyph_height, orig_stroke_px).
    """
    out = orig_rgba.copy()
    h, w = out.shape[:2]
    x0c = max(0, min(w - 1, x0))
    y0c = max(0, min(h - 1, y0))
    x1c = max(x0c + 1, min(w, x1))
    y1c = max(y0c + 1, min(h, y1))

    _fg_est, bg_est, bg_std, glyph_h, _glyph_w, orig_stroke_px = analyze_region_style(
        out, x0c, y0c, x1c, y1c
    )
    effective_bg = bg_rgba if bg_rgba is not None else bg_est
    is_flat = bg_std < 9.0

    if use_inpaint:
        if is_flat and bg_rgba is None:
            out[y0c:y1c, x0c:x1c] = effective_bg
        else:
            glyph_mask = extract_glyph_mask(out, x0c, y0c, x1c, y1c, effective_bg)
            if np.any(glyph_mask):
                kernel = np.ones((3, 3), dtype=np.uint8)
                local_mask = cv2.dilate(glyph_mask.astype(np.uint8) * 255, kernel, iterations=1)
            else:
                local_mask = np.full((y1c - y0c, x1c - x0c), 255, dtype=np.uint8)

            # Recortar un ROI con margen en vez de procesar toda la imagen en cv2.inpaint
            pad = 16
            rx0 = max(0, x0c - pad)
            ry0 = max(0, y0c - pad)
            rx1 = min(w, x1c + pad)
            ry1 = min(h, y1c + pad)
            roi_mask = np.zeros((ry1 - ry0, rx1 - rx0), dtype=np.uint8)
            oy0, oy1 = y0c - ry0, y1c - ry0
            ox0, ox1 = x0c - rx0, x1c - rx0
            roi_mask[oy0:oy1, ox0:ox1] = local_mask

            roi_rgba = out[ry0:ry1, rx0:rx1]
            bgr = cv2.cvtColor(roi_rgba[:, :, :3], cv2.COLOR_RGB2BGR)
            inpainted = cv2.inpaint(bgr, roi_mask, inpaintRadius=3, flags=cv2.INPAINT_TELEA)
            out[y0c:y1c, x0c:x1c, :3] = cv2.cvtColor(inpainted, cv2.COLOR_BGR2RGB)[oy0:oy1, ox0:ox1]

            # Evitar silueta alfa fantasma cuando el fondo es transparente o semitransparente
            if np.any(roi_rgba[:, :, 3] < 255):
                inpainted_a = cv2.inpaint(
                    roi_rgba[:, :, 3], roi_mask, inpaintRadius=3, flags=cv2.INPAINT_TELEA
                )
                out[y0c:y1c, x0c:x1c, 3] = inpainted_a[oy0:oy1, ox0:ox1]
    elif effective_bg is not None:
        out[y0c:y1c, x0c:x1c] = effective_bg

    # Invariante: solo dentro de [x0c, x1c) x [y0c, y1c)
    clean = orig_rgba.copy()
    clean[y0c:y1c, x0c:x1c] = out[y0c:y1c, x0c:x1c]
    return clean, glyph_h, orig_stroke_px


def render_text_on_background(
    orig_rgba: np.ndarray,
    erased_bg_rgba: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    new_text: str,
    font_path: Optional[Path],
    font_size: int,
    fg_rgba: tuple[int, int, int, int],
    offset_x: int = 0,
    offset_y: int = 0,
    auto_fit: bool = False,
    target_glyph_height: int = 0,
    alignment: str = "center",
    stroke_width: int = 0,
    auto_stroke: bool = False,
    target_stroke_px: float = 0.0,
) -> tuple[np.ndarray, int, int]:
    """Dibuja texto en vivo sobre un fondo previamente borrado.

    Devuelve (imagen_rgba, tamaño_efectivo, grosor_extra_aplicado).
    """
    h, w = orig_rgba.shape[:2]
    x0c = max(0, min(w - 1, x0))
    y0c = max(0, min(h - 1, y0))
    x1c = max(x0c + 1, min(w, x1))
    y1c = max(y0c + 1, min(h, y1))

    effective_size = max(6, font_size)
    if auto_fit and new_text.strip():
        target_h = max(8, target_glyph_height if target_glyph_height > 0 else (y1c - y0c))
        effective_size = fit_font_size_to_height(
            font_path,
            new_text,
            target_height=target_h,
            max_width=max(8, (x1c - x0c) - 2),
        )

    effective_stroke = max(0, int(stroke_width))
    if auto_stroke and new_text.strip() and target_stroke_px > 0.5:
        effective_stroke = estimate_stroke_extra_px(
            font_path, new_text, effective_size, target_stroke_px
        )

    pil_img = Image.fromarray(erased_bg_rgba.copy(), mode="RGBA")
    draw = ImageDraw.Draw(pil_img)

    if font_path is not None and Path(font_path).is_file():
        font = ImageFont.truetype(str(font_path), size=effective_size)
    else:
        font = ImageFont.load_default()

    if alignment == "left":
        tx = x0c + 2 + offset_x
        anchor = "lm"
    elif alignment == "right":
        tx = x1c - 2 + offset_x
        anchor = "rm"
    else:
        tx = (x0c + x1c) / 2.0 + offset_x
        anchor = "mm"
    ty = (y0c + y1c) / 2.0 + offset_y

    if new_text:
        draw.text(
            (tx, ty),
            new_text,
            fill=fg_rgba,
            font=font,
            anchor=anchor,
            stroke_width=effective_stroke,
            stroke_fill=fg_rgba,
        )

    rendered = np.asarray(pil_img, dtype=np.uint8)
    result = orig_rgba.copy()
    result[y0c:y1c, x0c:x1c] = rendered[y0c:y1c, x0c:x1c]
    return result, effective_size, effective_stroke


def replace_text_in_rgba(
    orig_rgba: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    new_text: str,
    font_path: Optional[Path],
    font_size: int,
    fg_rgba: tuple[int, int, int, int],
    bg_rgba: Optional[tuple[int, int, int, int]] = None,
    use_inpaint: bool = True,
    offset_x: int = 0,
    offset_y: int = 0,
    auto_fit: bool = False,
    alignment: str = "center",
    stroke_width: int = 0,
    auto_stroke: bool = False,
) -> np.ndarray:
    """Devuelve una NUEVA imagen RGBA con el texto reemplazado estrictamente dentro de [x0, x1) x [y0, y1)."""
    erased_bg, glyph_h, orig_stroke_px = prepare_erased_background(
        orig_rgba, x0, y0, x1, y1, bg_rgba=bg_rgba, use_inpaint=use_inpaint
    )
    result, _eff_sz, _eff_sw = render_text_on_background(
        orig_rgba=orig_rgba,
        erased_bg_rgba=erased_bg,
        x0=x0,
        y0=y0,
        x1=x1,
        y1=y1,
        new_text=new_text,
        font_path=font_path,
        font_size=font_size,
        fg_rgba=fg_rgba,
        offset_x=offset_x,
        offset_y=offset_y,
        auto_fit=auto_fit,
        target_glyph_height=glyph_h,
        alignment=alignment,
        stroke_width=stroke_width,
        auto_stroke=auto_stroke,
        target_stroke_px=orig_stroke_px,
    )
    return result
