"""Detección local de texto (OCR), extracción de máscara de glifos y muestreo de colores."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

import cv2
import numpy as np

_OCR_ENGINE = None


@dataclass
class DetectedTextRegion:
    """Región de texto detectada con colores dominantes, varianza de fondo y métricas de glifos."""

    text: str
    x0: int
    y0: int
    x1: int
    y1: int
    confidence: float
    fg_rgba: tuple[int, int, int, int]
    bg_rgba: tuple[int, int, int, int]
    estimated_font_size: int
    bg_std: float = 0.0
    is_flat_bg: bool = True
    glyph_height: int = 0
    glyph_width: int = 0
    stroke_width_px: float = 0.0


def _get_ocr():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def _dominant_color_rgb(pixels_rgb: np.ndarray) -> tuple[int, int, int]:
    """Calcula el color dominante evitando mezclar dos colores en textos bicolor."""
    if len(pixels_rgb) == 0:
        return (255, 255, 255)
    # Cuantizar en bins de 16 para hallar el pico modal más poblado
    bins = (pixels_rgb.astype(np.int32) // 16)
    keys = bins[:, 0] * 256 + bins[:, 1] * 16 + bins[:, 2]
    vals, counts = np.unique(keys, return_counts=True)
    best_key = vals[int(np.argmax(counts))]
    cluster = pixels_rgb[keys == best_key]
    med = np.median(cluster, axis=0).astype(int)
    return int(med[0]), int(med[1]), int(med[2])


def extract_glyph_mask(
    rgba: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
    bg_rgba: tuple[int, int, int, int],
) -> np.ndarray:
    """Extrae una máscara binaria booleana (H_box, W_box) de los píxeles de texto usando Otsu."""
    h, w = rgba.shape[:2]
    x0c = max(0, min(w - 1, x0))
    y0c = max(0, min(h - 1, y0))
    x1c = max(x0c + 1, min(w, x1))
    y1c = max(y0c + 1, min(h, y1))

    patch_rgb = rgba[y0c:y1c, x0c:x1c, :3].astype(np.float32)
    bg_vec = np.array(bg_rgba[:3], dtype=np.float32)
    # Distancia perceptual ponderada al color de fondo
    diff = patch_rgb - bg_vec
    dist = np.sqrt(
        0.299 * (diff[:, :, 0] ** 2)
        + 0.587 * (diff[:, :, 1] ** 2)
        + 0.114 * (diff[:, :, 2] ** 2)
    )
    max_d = float(dist.max())
    if max_d < 8.0:
        return np.zeros((y1c - y0c, x1c - x0c), dtype=bool)

    dist_u8 = np.clip((dist / max_d) * 255.0, 0, 255).astype(np.uint8)
    otsu_thresh, mask_u8 = cv2.threshold(dist_u8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    # Evitar capturar ruido tenue cuando el contraste real es bajo
    min_abs = 28.0
    mask = (mask_u8 > 0) & (dist >= min(min_abs, max_d * 0.35))
    if not np.any(mask) and otsu_thresh > 0:
        mask = dist >= max_d * 0.5
    return mask


def estimate_stroke_width(mask_bool: np.ndarray) -> float:
    """Estima el grosor medio real del trazo (en px) mediante transformada de distancia."""
    if not np.any(mask_bool):
        return 0.0
    # Rellenar con borde 0 para evitar FLT_MAX de OpenCV cuando toda la máscara vale 1
    m_u8 = cv2.copyMakeBorder(mask_bool.astype(np.uint8), 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    dist = cv2.distanceTransform(m_u8, cv2.DIST_L2, 5)
    dilated = cv2.dilate(dist, np.ones((3, 3), dtype=np.uint8))
    ridge = dist[(m_u8 > 0) & (dist >= dilated - 1e-4) & (dist > 0.5) & (dist < 1e6)].astype(np.float64)
    if ridge.size == 0:
        vals = dist[(m_u8 > 0) & (dist < 1e6)].astype(np.float64)
        return float(np.median(vals) * 2.0) if vals.size else 0.0
    return float(np.median(ridge) * 2.0)


def sample_region_colors(
    rgba: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int]]:
    """Estima el color de texto (fg) y de fondo (bg) de una caja [x0, x1) x [y0, y1)."""
    fg, bg, _std, _gh, _gw, _sw = analyze_region_style(rgba, x0, y0, x1, y1)
    return fg, bg


def analyze_region_style(
    rgba: np.ndarray,
    x0: int,
    y0: int,
    x1: int,
    y1: int,
) -> tuple[tuple[int, int, int, int], tuple[int, int, int, int], float, int, int, float]:
    """Analiza fondo, color dominante, uniformidad, tamaño y grosor de trazo del glifo."""
    h, w = rgba.shape[:2]
    x0c = max(0, min(w - 1, x0))
    y0c = max(0, min(h - 1, y0))
    x1c = max(x0c + 1, min(w, x1))
    y1c = max(y0c + 1, min(h, y1))

    box_h = y1c - y0c
    box_w = x1c - x0c
    pad = max(3, min(10, box_h // 6))

    bx0 = max(0, x0c - pad)
    by0 = max(0, y0c - pad)
    bx1 = min(w, x1c + pad)
    by1 = min(h, y1c + pad)

    border_parts = [
        rgba[by0:y0c, bx0:bx1].reshape(-1, 4),
        rgba[y1c:by1, bx0:bx1].reshape(-1, 4),
        rgba[y0c:y1c, bx0:x0c].reshape(-1, 4),
        rgba[y0c:y1c, x1c:bx1].reshape(-1, 4),
    ]
    border_parts = [bp for bp in border_parts if len(bp) > 0]
    if border_parts:
        border_pixels = np.concatenate(border_parts, axis=0)
    else:
        border_pixels = rgba[y0c:y1c, x0c:x1c].reshape(-1, 4)

    bg_med = np.median(border_pixels, axis=0).astype(int)
    bg_rgba = (int(bg_med[0]), int(bg_med[1]), int(bg_med[2]), int(bg_med[3]))
    # Usar desviación robusta (MAD * 1.4826) para que una línea vecina no rompa la detección de fondo plano
    mad = np.median(np.abs(border_pixels[:, :3].astype(np.float32) - bg_med[:3]), axis=0)
    bg_std = float(np.mean(mad) * 1.4826)

    mask = extract_glyph_mask(rgba, x0c, y0c, x1c, y1c, bg_rgba)
    if np.any(mask):
        fg_pixels = rgba[y0c:y1c, x0c:x1c, :3][mask]
        fr, fg_c, fb = _dominant_color_rgb(fg_pixels)
        fg_rgba = (fr, fg_c, fb, 255)
        ys, xs = np.nonzero(mask)
        glyph_h = int(ys.max() - ys.min()) + 1
        glyph_w = int(xs.max() - xs.min()) + 1
        stroke_px = estimate_stroke_width(mask)
    else:
        fg_rgba = (255, 255, 255, 255) if sum(bg_rgba[:3]) < 384 else (0, 0, 0, 255)
        glyph_h = box_h
        glyph_w = box_w
        stroke_px = 0.0

    return fg_rgba, bg_rgba, bg_std, glyph_h, glyph_w, stroke_px


def detect_text_regions(
    rgba: np.ndarray,
    min_confidence: float = 0.35,
    upscale_if_small: bool = True,
    roi: Optional[tuple[int, int, int, int]] = None,
) -> list[DetectedTextRegion]:
    """Ejecuta OCR local sobre toda la imagen o únicamente dentro de la caja roi=(x0, y0, x1, y1)."""
    h, w = rgba.shape[:2]
    if roi is not None:
        rx0, ry0, rx1, ry1 = roi
        ox0 = max(0, min(w - 1, int(rx0)))
        oy0 = max(0, min(h - 1, int(ry0)))
        ox1 = max(ox0 + 1, min(w, int(rx1)))
        oy1 = max(oy0 + 1, min(h, int(ry1)))
        sub_rgba = rgba[oy0:oy1, ox0:ox1]
        sub_h, sub_w = sub_rgba.shape[:2]
        fg_roi, bg_roi, bg_std_roi, gh_roi, gw_roi, sw_roi = analyze_region_style(
            rgba, ox0, oy0, ox1, oy1
        )
        # Añadir margen silencioso del color de fondo para no recortar bordes de glifos
        margin = 20
        padded = np.empty((sub_h + margin * 2, sub_w + margin * 2, 3), dtype=np.uint8)
        padded[:, :] = bg_roi[:3]
        padded[margin : margin + sub_h, margin : margin + sub_w] = sub_rgba[:, :, :3]
        rgb_src = padded
        base_offset_x = ox0 - margin
        base_offset_y = oy0 - margin
        max_dim = max(sub_h, sub_w)
        scale = 2.0 if (upscale_if_small and max_dim < 420) else 1.0
    else:
        ox0, oy0, ox1, oy1 = 0, 0, w, h
        rgb_src = rgba[:, :, :3]
        base_offset_x = 0
        base_offset_y = 0
        fg_roi = bg_roi = (0, 0, 0, 255)
        bg_std_roi = 0.0
        gh_roi = gw_roi = 0
        sw_roi = 0.0
        scale = 2.0 if (upscale_if_small and max(h, w) < 600) else 1.0

    if scale != 1.0:
        rgb_in = cv2.resize(
            rgb_src,
            (int(rgb_src.shape[1] * scale), int(rgb_src.shape[0] * scale)),
            interpolation=cv2.INTER_CUBIC,
        )
    else:
        rgb_in = rgb_src

    ocr = _get_ocr()
    result, _ = ocr(rgb_in)

    regions: list[DetectedTextRegion] = []
    if result:
        for item in result:
            pts, text, conf = item
            conf_f = float(conf)
            clean_text = str(text).strip()
            if conf_f < min_confidence or not clean_text:
                continue
            xs = [p[0] / scale + base_offset_x for p in pts]
            ys = [p[1] / scale + base_offset_y for p in pts]
            x0 = max(ox0, int(np.floor(min(xs))))
            y0 = max(oy0, int(np.floor(min(ys))))
            x1 = min(ox1, int(np.ceil(max(xs))))
            y1 = min(oy1, int(np.ceil(max(ys))))
            if x1 <= x0 or y1 <= y0:
                continue

            fg_rgba, bg_rgba, bg_std, glyph_h, glyph_w, stroke_px = analyze_region_style(
                rgba, x0, y0, x1, y1
            )
            est_size = max(8, int(round(glyph_h * 1.32)))
            regions.append(
                DetectedTextRegion(
                    text=clean_text,
                    x0=x0,
                    y0=y0,
                    x1=x1,
                    y1=y1,
                    confidence=conf_f,
                    fg_rgba=fg_rgba,
                    bg_rgba=bg_rgba,
                    estimated_font_size=est_size,
                    bg_std=bg_std,
                    is_flat_bg=bg_std < 9.0,
                    glyph_height=glyph_h,
                    glyph_width=glyph_w,
                    stroke_width_px=stroke_px,
                )
            )

    # Respaldo directo de reconocimiento cuando el usuario encerró una caja muy ajustada
    # y el detector de cajas no encontró texto suficiente.
    if roi is not None and not regions:
        rec_res, _ = ocr(rgb_in, use_det=False, use_cls=False, use_rec=True)
        if rec_res:
            first = rec_res[0]
            if isinstance(first, (list, tuple)) and len(first) >= 2:
                txt = str(first[0]).strip()
                conf_f = float(first[1])
                if txt and conf_f >= min(0.2, min_confidence):
                    est_size = max(8, int(round((gh_roi if gh_roi > 0 else (oy1 - oy0)) * 1.32)))
                    regions.append(
                        DetectedTextRegion(
                            text=txt,
                            x0=ox0,
                            y0=oy0,
                            x1=ox1,
                            y1=oy1,
                            confidence=conf_f,
                            fg_rgba=fg_roi,
                            bg_rgba=bg_roi,
                            estimated_font_size=est_size,
                            bg_std=bg_std_roi,
                            is_flat_bg=bg_std_roi < 9.0,
                            glyph_height=gh_roi,
                            glyph_width=gw_roi,
                            stroke_width_px=sw_roi,
                        )
                    )

    return regions
