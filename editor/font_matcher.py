"""Motor calibrado local de reconocimiento visual de fuentes por similitud de glifos y estilo."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

import cv2
import numpy as np
from PIL import Image, ImageDraw, ImageFont

from editor.text_detect import estimate_stroke_width, extract_glyph_mask

CALIBRATION_PATH = Path(__file__).with_name("calibration.json")
CANONICAL_HEIGHT = 48
MAX_CANONICAL_WIDTH = 960

DEFAULT_WEIGHTS: dict[str, float] = {
    "w_iou": 0.28,
    "w_soft": 0.20,
    "w_edge": 0.14,
    "w_proj": 0.12,
    "w_aspect": 0.11,
    "w_density": 0.05,
    "w_style": 0.10,
}


@dataclass(frozen=True)
class FontStyleProfile:
    """Perfil tipográfico estimado directamente de los píxeles del glifo."""

    category: str  # "Serif" | "Sans Serif" | "Display"
    weight_class: str  # "Light" | "Regular" | "Bold" | "Black"
    is_italic: bool
    stroke_contrast: float
    serif_score: float
    preferred_google_weight: str

    @property
    def summary_es(self) -> str:
        incl = " Cursiva" if self.is_italic else ""
        return f"{self.category} · {self.weight_class}{incl}"


@dataclass(frozen=True)
class FontMatch:
    """Resultado puntuado de coincidencia visual para una fuente candidata."""

    font_path: Path
    family: str
    style: str
    source: str
    score: float
    match_pct: int
    iou: float
    aspect_sim: float
    density_sim: float


def load_calibrated_weights() -> dict[str, float]:
    """Carga los pesos calibrados si existen; de lo contrario usa los predeterminados."""
    if CALIBRATION_PATH.is_file():
        try:
            data = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
            weights = data.get("weights", {})
            if all(k in weights for k in DEFAULT_WEIGHTS):
                return {k: float(weights[k]) for k in DEFAULT_WEIGHTS}
        except Exception:
            pass
    return dict(DEFAULT_WEIGHTS)


def _normalize_glyph_mask(
    mask_bool: np.ndarray,
    target_h: int = CANONICAL_HEIGHT,
) -> tuple[np.ndarray, float, float]:
    """Recorta al bbox ajustado de la máscara y normaliza altura preservando aspecto."""
    ys, xs = np.nonzero(mask_bool)
    if len(ys) == 0:
        return np.zeros((target_h, target_h), dtype=np.uint8), 1.0, 0.0
    crop = mask_bool[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1].astype(np.uint8)
    ch, cw = crop.shape
    aspect = cw / max(1.0, float(ch))
    density = float(np.count_nonzero(crop)) / float(ch * cw)
    new_w = max(4, min(MAX_CANONICAL_WIDTH, int(round(aspect * target_h))))
    resized = cv2.resize(crop * 255, (new_w, target_h), interpolation=cv2.INTER_AREA)
    norm = (resized > 127).astype(np.uint8)
    return norm, aspect, density


def _edge_map(mask_u8: np.ndarray) -> np.ndarray:
    """Extrae contornos binarios (borde morfológico) para distinguir remates y curvas."""
    kernel = np.ones((3, 3), dtype=np.uint8)
    grad = cv2.morphologyEx(mask_u8, cv2.MORPH_GRADIENT, kernel)
    return (grad > 0).astype(np.uint8)


def _cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na < 1e-6 or nb < 1e-6:
        return 0.0
    return float(np.dot(a, b) / (na * nb))


def _compute_style_metrics(mask_u8: np.ndarray) -> tuple[float, float, float]:
    """Devuelve (stroke_contrast, serif_score, italic_angle_score) a partir de la máscara normalizada."""
    h, w = mask_u8.shape
    if h < 8 or w < 8 or not np.any(mask_u8):
        return 1.0, 0.0, 0.0

    f_img = mask_u8.astype(np.float32)
    gx = np.abs(cv2.Sobel(f_img, cv2.CV_32F, 1, 0, ksize=3))
    gy = np.abs(cv2.Sobel(f_img, cv2.CV_32F, 0, 1, ksize=3))
    sum_gx = float(gx.sum()) + 1e-6
    sum_gy = float(gy.sum()) + 1e-6

    hv_ratio = sum_gy / sum_gx
    top_band = gy[: max(2, int(h * 0.16)), :]
    bot_band = gy[max(0, h - max(2, int(h * 0.16))) :, :]
    mid_band = gy[int(h * 0.25) : int(h * 0.75), :]
    band_energy = float(top_band.sum() + bot_band.sum()) / (float(mid_band.sum()) + 1e-6)

    # Borde 0 para evitar FLT_MAX cuando la máscara está totalmente llena
    m_pad = cv2.copyMakeBorder(mask_u8, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=0)
    dist = cv2.distanceTransform(m_pad, cv2.DIST_L2, 5)
    dil = cv2.dilate(dist, np.ones((3, 3), dtype=np.uint8))
    ridge = dist[(m_pad > 0) & (dist >= dil - 1e-4) & (dist > 0.5) & (dist < 1e6)].astype(np.float64)
    if ridge.size > 4:
        stroke_cv = float(np.std(ridge) / max(float(np.mean(ridge)), 1e-4))
    else:
        stroke_cv = 0.0

    stroke_contrast = float(np.clip(1.0 + stroke_cv * 2.2, 1.0, 3.0))
    serif_score = float(
        np.clip(
            (stroke_cv * 1.45)
            + max(0.0, band_energy - 0.55) * 0.45
            + max(0.0, hv_ratio - 0.88) * 0.5,
            0.0,
            1.0,
        )
    )

    def _vert_sharpness(img: np.ndarray) -> float:
        col_proj = img.sum(axis=0)
        return float(np.mean(np.diff(col_proj) ** 2)) if col_proj.size > 1 else 0.0

    base_sharp = _vert_sharpness(f_img)
    best_slant_sharp = base_sharp
    for tan_a in (0.14, 0.22, 0.30):
        M = np.float32([[1, tan_a, -tan_a * h * 0.5], [0, 1, 0]])
        sheared = cv2.warpAffine(f_img, M, (w, h), flags=cv2.INTER_LINEAR, borderValue=0)
        sh = _vert_sharpness(sheared)
        if sh > best_slant_sharp:
            best_slant_sharp = sh

    italic_score = float(np.clip((best_slant_sharp / max(base_sharp, 1e-6)) - 1.0, 0.0, 1.0))
    return stroke_contrast, serif_score, italic_score


def classify_glyph_style(mask_bool: np.ndarray) -> FontStyleProfile:
    """Clasifica el estilo visual del texto (Serif/Sans, peso y cursiva) desde la máscara."""
    norm, _aspect, density = _normalize_glyph_mask(mask_bool)
    stroke_px = estimate_stroke_width(norm > 0)
    ratio = stroke_px / float(CANONICAL_HEIGHT)

    if ratio >= 0.21 or density >= 0.48:
        weight_class, g_weight = "Black", "900"
    elif ratio >= 0.14 or density >= 0.37:
        weight_class, g_weight = "Bold", "700"
    elif ratio <= 0.08 and density <= 0.24:
        weight_class, g_weight = "Light", "300"
    else:
        weight_class, g_weight = "Regular", "400"

    contrast, serif_score, italic_score = _compute_style_metrics(norm)
    is_italic = italic_score >= 0.28

    if serif_score >= 0.48:
        category = "Serif"
    elif weight_class == "Black" and contrast >= 1.55:
        category = "Display"
    else:
        category = "Sans Serif"

    return FontStyleProfile(
        category=category,
        weight_class=weight_class,
        is_italic=is_italic,
        stroke_contrast=contrast,
        serif_score=serif_score,
        preferred_google_weight=g_weight,
    )


def _render_candidate_mask(
    font_path: Path,
    text: str,
    target_h: int = CANONICAL_HEIGHT,
) -> Optional[tuple[np.ndarray, float, float, tuple[float, float, float]]]:
    """Renderiza el texto completo con la fuente candidata y extrae su máscara + métricas de estilo."""
    if not text.strip():
        return None
    render_size = 56 if len(text) <= 18 else (44 if len(text) <= 32 else 36)
    try:
        font = ImageFont.truetype(str(font_path), size=render_size)
        bbox = font.getbbox(text)
    except Exception:
        return None
    bw = bbox[2] - bbox[0]
    bh = bbox[3] - bbox[1]
    if bw <= 0 or bh <= 0:
        return None

    pad = 8
    img = Image.new("L", (bw + pad * 2, bh + pad * 2), 0)
    draw = ImageDraw.Draw(img)
    draw.text((pad - bbox[0], pad - bbox[1]), text, fill=255, font=font)
    arr = np.asarray(img, dtype=np.uint8) > 100
    norm, aspect, density = _normalize_glyph_mask(arr, target_h=target_h)
    style_feats = _compute_style_metrics(norm)
    return norm, aspect, density, style_feats


def score_glyph_pair(
    ref_norm: np.ndarray,
    ref_aspect: float,
    ref_density: float,
    ref_edge: np.ndarray,
    ref_style: tuple[float, float, float],
    cand_norm: np.ndarray,
    cand_aspect: float,
    cand_density: float,
    cand_style: tuple[float, float, float],
    weights: dict[str, float],
) -> tuple[float, float, float, float]:
    """Calcula similitud compuesta: IoU, correlación suave, bordes, proyecciones, aspecto, densidad y estilo."""
    th, tw = ref_norm.shape
    if cand_norm.shape[1] != tw or cand_norm.shape[0] != th:
        cand_aligned = (
            cv2.resize(cand_norm * 255, (tw, th), interpolation=cv2.INTER_AREA) > 127
        ).astype(np.uint8)
    else:
        cand_aligned = cand_norm

    inter = float(np.count_nonzero(ref_norm & cand_aligned))
    union = float(np.count_nonzero(ref_norm | cand_aligned))
    iou = inter / union if union > 0 else 0.0

    ref_blur = cv2.GaussianBlur(ref_norm.astype(np.float32), (3, 3), 0.8)
    cand_blur = cv2.GaussianBlur(cand_aligned.astype(np.float32), (3, 3), 0.8)
    soft_sim = _cosine_sim(ref_blur.ravel(), cand_blur.ravel())

    # Perfiles de proyección horizontal (altura-x, ascendentes, descendentes) y vertical (ritmo de trazos)
    proj_h_sim = _cosine_sim(ref_norm.sum(axis=1).astype(np.float32), cand_aligned.sum(axis=1).astype(np.float32))
    proj_v_sim = _cosine_sim(ref_norm.sum(axis=0).astype(np.float32), cand_aligned.sum(axis=0).astype(np.float32))
    proj_sim = 0.55 * proj_h_sim + 0.45 * proj_v_sim

    cand_edge = _edge_map(cand_aligned)
    kernel = np.ones((3, 3), dtype=np.uint8)
    ref_e_dil = cv2.dilate(ref_edge, kernel, iterations=1)
    cand_e_dil = cv2.dilate(cand_edge, kernel, iterations=1)
    e_hit = float(np.count_nonzero(ref_edge & cand_e_dil) + np.count_nonzero(cand_edge & ref_e_dil))
    e_tot = float(np.count_nonzero(ref_edge) + np.count_nonzero(cand_edge))
    edge_sim = e_hit / e_tot if e_tot > 0 else 0.0

    aspect_sim = min(ref_aspect, cand_aspect) / max(ref_aspect, cand_aspect, 1e-6)
    density_sim = 1.0 - min(1.0, abs(ref_density - cand_density) / 0.45)

    r_con, r_ser, r_it = ref_style
    c_con, c_ser, c_it = cand_style
    con_sim = 1.0 - min(1.0, abs(r_con - c_con) / 1.5)
    ser_sim = 1.0 - min(1.0, abs(r_ser - c_ser))
    it_sim = 1.0 - min(1.0, abs(r_it - c_it) / 0.8)
    style_sim = 0.40 * ser_sim + 0.35 * con_sim + 0.25 * it_sim

    score = (
        weights["w_iou"] * iou
        + weights["w_soft"] * soft_sim
        + weights["w_edge"] * edge_sim
        + weights["w_proj"] * proj_sim
        + weights["w_aspect"] * aspect_sim
        + weights["w_density"] * density_sim
        + weights["w_style"] * style_sim
    )
    return float(score), iou, aspect_sim, density_sim


def rank_fonts_by_glyph_match(
    rgba: np.ndarray,
    box: tuple[int, int, int, int],
    text: str,
    fonts: Sequence,
    bg_rgba: tuple[int, int, int, int],
    limit: int = 12,
    weights: Optional[dict[str, float]] = None,
) -> list[FontMatch]:
    """Compara el texto completo original contra las fuentes candidatas usando glifos, proyecciones y estilo."""
    if not fonts:
        return []
    x0, y0, x1, y1 = box
    ref_mask = extract_glyph_mask(rgba, x0, y0, x1, y1, bg_rgba)
    if not np.any(ref_mask):
        return []

    w_map = weights if weights is not None else load_calibrated_weights()
    ref_norm, ref_aspect, ref_density = _normalize_glyph_mask(ref_mask)
    ref_edge = _edge_map(ref_norm)
    ref_style = _compute_style_metrics(ref_norm)
    probe_text = text.strip()

    results: list[FontMatch] = []
    if not probe_text:
        return []

    seen_fs: set[tuple[str, str]] = set()
    for f in fonts:
        key = (f.family.lower(), f.style.lower())
        if key in seen_fs:
            continue
        seen_fs.add(key)

        rendered = _render_candidate_mask(f.path, probe_text)
        if rendered is None:
            continue
        cand_norm, cand_aspect, cand_density, cand_style = rendered
        if max(ref_aspect, cand_aspect) / max(min(ref_aspect, cand_aspect), 1e-6) > 2.2:
            continue

        sc, iou, a_sim, d_sim = score_glyph_pair(
            ref_norm, ref_aspect, ref_density, ref_edge, ref_style,
            cand_norm, cand_aspect, cand_density, cand_style,
            w_map,
        )
        pct = int(max(0, min(100, round(sc * 100.0))))
        results.append(
            FontMatch(
                font_path=f.path,
                family=f.family,
                style=f.style,
                source=f.source,
                score=sc,
                match_pct=pct,
                iou=iou,
                aspect_sim=a_sim,
                density_sim=d_sim,
            )
        )

    results.sort(key=lambda m: (-m.score, m.family.lower()))
    return results[:limit]


def fit_font_size_to_height(
    font_path: Optional[Path],
    text: str,
    target_height: int,
    max_width: Optional[int] = None,
) -> int:
    """Ajusta el tamaño en píxeles para que la altura real de glifos coincida con target_height."""
    if font_path is None or not Path(font_path).is_file() or not text.strip():
        return max(8, target_height)
    lo, hi = 6, 400
    best = max(8, target_height)
    best_err = 1e9
    for _ in range(12):
        mid = (lo + hi) // 2
        try:
            font = ImageFont.truetype(str(font_path), size=mid)
            bbox = font.getbbox(text)
        except Exception:
            break
        gh = bbox[3] - bbox[1]
        gw = bbox[2] - bbox[0]
        err = abs(gh - target_height)
        if err < best_err and (max_width is None or gw <= max_width):
            best_err = err
            best = mid
        if gh < target_height and (max_width is None or gw <= max_width):
            lo = mid + 1
        else:
            hi = mid - 1
    return max(6, best)


def estimate_stroke_extra_px(
    font_path: Optional[Path],
    text: str,
    font_size: int,
    target_stroke_px: float,
) -> int:
    """Calcula cuántos px de stroke_width adicional necesita una fuente para igualar el grosor original."""
    if font_path is None or not Path(font_path).is_file() or not text.strip() or target_stroke_px <= 0.5:
        return 0
    try:
        font = ImageFont.truetype(str(font_path), size=max(6, font_size))
        bbox = font.getbbox(text)
    except Exception:
        return 0
    bw = bbox[2] - bbox[0]
    bh = bbox[3] - bbox[1]
    if bw <= 0 or bh <= 0:
        return 0
    pad = 8
    img = Image.new("L", (bw + pad * 2, bh + pad * 2), 0)
    d = ImageDraw.Draw(img)
    d.text((pad - bbox[0], pad - bbox[1]), text, fill=255, font=font)
    mask = np.asarray(img, dtype=np.uint8) > 100
    cand_stroke = estimate_stroke_width(mask)
    diff = target_stroke_px - cand_stroke
    if diff <= 0.9:
        return 0
    return int(max(0, min(12, round(diff / 2.0))))


def _build_eval_items(
    sample_fonts: Sequence,
    texts: Sequence[str],
    cand_cache: dict,
    rng: np.random.Generator,
    bg_rgb: tuple[int, int, int],
    fg_rgb: tuple[int, int, int],
    blur_sigma: float = 0.0,
) -> list:
    items = []
    for f in sample_fonts:
        for txt in texts:
            if (f.path, txt) not in cand_cache:
                continue
            w_img = 360 if len(txt) <= 10 else 760
            img = Image.new("RGBA", (w_img, 112), (*bg_rgb, 255))
            d = ImageDraw.Draw(img)
            try:
                font = ImageFont.truetype(str(f.path), size=38)
                d.text((20, 26), txt, fill=(*fg_rgb, 255), font=font)
            except Exception:
                continue
            arr = np.asarray(img, dtype=np.float32)
            if blur_sigma > 0:
                arr[:, :, :3] = cv2.GaussianBlur(arr[:, :, :3], (3, 3), blur_sigma)
            noise = rng.integers(-8, 9, size=arr[:, :, :3].shape)
            arr[:, :, :3] = np.clip(arr[:, :, :3] + noise, 0, 255)
            arr_u8 = arr.astype(np.uint8)
            ref_mask = extract_glyph_mask(arr_u8, 12, 14, w_img - 12, 98, (*bg_rgb, 255))
            if not np.any(ref_mask):
                continue
            ref_norm, ref_aspect, ref_density = _normalize_glyph_mask(ref_mask)
            ref_edge = _edge_map(ref_norm)
            ref_style = _compute_style_metrics(ref_norm)
            items.append((f.path, txt, ref_norm, ref_aspect, ref_density, ref_edge, ref_style))
    return items


def _eval_weights(items: list, sample_fonts: Sequence, cand_cache: dict, w_map: dict[str, float]) -> tuple[float, float]:
    top1_hits = 0
    top3_hits = 0
    for true_path, txt, rn, ra, rd, re_, rst in items:
        scored = []
        for f in sample_fonts:
            c = cand_cache.get((f.path, txt))
            if c is None:
                continue
            sc, _, _, _ = score_glyph_pair(rn, ra, rd, re_, rst, c[0], c[1], c[2], c[3], w_map)
            scored.append((sc, f.path))
        scored.sort(key=lambda x: -x[0])
        top_paths = [p for _, p in scored[:3]]
        if top_paths and top_paths[0] == true_path:
            top1_hits += 1
        if true_path in top_paths:
            top3_hits += 1
    n = max(1, len(items))
    return top1_hits / n, top3_hits / n


def calibrate_and_save_weights(fonts: Sequence) -> dict:
    """Calibra los pesos en conjunto de entrenamiento y valida en textos NO vistos (con blur/ruido)."""
    sample_fonts = []
    seen = set()
    target_names = (
        "arial", "verdana", "tahoma", "georgia", "consolas", "impact",
        "segoe ui", "calibri", "trebuchet", "times new roman", "palatino", "cambria",
        "courier new", "comic sans", "franklin gothic",
    )
    for f in fonts:
        if f.path.suffix.lower() != ".ttf":
            continue
        k = (f.family.lower(), f.style.lower())
        if k in seen:
            continue
        seen.add(k)
        if any(n in f.family.lower() for n in target_names):
            sample_fonts.append(f)
        if len(sample_fonts) >= 24:
            break

    if len(sample_fonts) < 4:
        return {"weights": DEFAULT_WEIGHTS, "train_top1": 0.0, "val_top1": 0.0}

    train_texts = ["$15", "Logo", "Amanecer", "Banner"]
    val_texts = ["$99", "Molienda", "El primer aroma de Izalco", "PRECIO"]
    cand_cache: dict = {}
    for f in sample_fonts:
        for txt in train_texts + val_texts:
            r = _render_candidate_mask(f.path, txt)
            if r is not None:
                cand_cache[(f.path, txt)] = r

    rng = np.random.default_rng(202612)
    train_items = _build_eval_items(
        sample_fonts, train_texts, cand_cache, rng, bg_rgb=(16, 16, 20), fg_rgb=(249, 115, 22), blur_sigma=0.4
    )
    val_items = _build_eval_items(
        sample_fonts, val_texts, cand_cache, rng, bg_rgb=(251, 245, 233), fg_rgb=(24, 52, 38), blur_sigma=0.6
    )

    candidates_w = [
        {"w_iou": 0.28, "w_soft": 0.20, "w_edge": 0.14, "w_proj": 0.12, "w_aspect": 0.11, "w_density": 0.05, "w_style": 0.10},
        {"w_iou": 0.22, "w_soft": 0.24, "w_edge": 0.14, "w_proj": 0.16, "w_aspect": 0.10, "w_density": 0.04, "w_style": 0.10},
        {"w_iou": 0.24, "w_soft": 0.22, "w_edge": 0.16, "w_proj": 0.10, "w_aspect": 0.10, "w_density": 0.05, "w_style": 0.13},
        {"w_iou": 0.34, "w_soft": 0.18, "w_edge": 0.12, "w_proj": 0.10, "w_aspect": 0.11, "w_density": 0.05, "w_style": 0.10},
        {"w_iou": 0.20, "w_soft": 0.26, "w_edge": 0.12, "w_proj": 0.18, "w_aspect": 0.09, "w_density": 0.05, "w_style": 0.10},
    ]

    best_w = DEFAULT_WEIGHTS
    best_train = (0.0, 0.0)
    for w_map in candidates_w:
        t1, t3 = _eval_weights(train_items, sample_fonts, cand_cache, w_map)
        if (t1, t3) > best_train:
            best_train = (t1, t3)
            best_w = w_map

    v1, v3 = _eval_weights(val_items, sample_fonts, cand_cache, best_w)
    summary = {
        "weights": best_w,
        "train_top1": round(best_train[0], 4),
        "train_top3": round(best_train[1], 4),
        "val_top1": round(v1, 4),
        "val_top3": round(v3, 4),
        "train_samples": len(train_items),
        "val_samples": len(val_items),
        "fonts_evaluated": len(sample_fonts),
    }
    CALIBRATION_PATH.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    return summary
