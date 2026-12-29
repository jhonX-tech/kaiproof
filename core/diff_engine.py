"""Motor de comparación píxel a píxel, clasificación por zonas y agrupación de regiones."""

from __future__ import annotations

import threading
from typing import Optional, Sequence

import cv2
import numpy as np

from core.models import (
    MAX_REGIONS_PER_CATEGORY,
    REGION_BLOCK_SIZE,
    AuditStatus,
    DiffRegion,
    DiffResult,
    MetadataComparison,
    PixelCategory,
    ZoneRect,
)
from core.zones import (
    build_zone_mask,
    compute_authorized_percentage,
)


def _is_cancelled(cancel_event: Optional[threading.Event]) -> bool:
    return cancel_event is not None and cancel_event.is_set()


def _group_category_regions(
    cat_mask_u8: np.ndarray,
    category: PixelCategory,
    start_id: int,
    block_size: int = REGION_BLOCK_SIZE,
    max_regions: int = MAX_REGIONS_PER_CATEGORY,
    cancel_event: Optional[threading.Event] = None,
) -> list[DiffRegion]:
    """Agrupa píxeles de una única categoría usando conectividad de 8 vecinos sin descartar ningún píxel."""
    if not np.any(cat_mask_u8):
        return []

    num_labels, _labels, stats, _centroids = cv2.connectedComponentsWithStats(
        cat_mask_u8, connectivity=8, ltype=cv2.CV_32S
    )
    num_components = num_labels - 1
    if num_components <= 0:
        return []

    regions: list[DiffRegion] = []
    if num_components <= max_regions:
        for label_idx in range(1, num_labels):
            if _is_cancelled(cancel_event):
                return []
            x0 = int(stats[label_idx, cv2.CC_STAT_LEFT])
            y0 = int(stats[label_idx, cv2.CC_STAT_TOP])
            w = int(stats[label_idx, cv2.CC_STAT_WIDTH])
            h = int(stats[label_idx, cv2.CC_STAT_HEIGHT])
            area = int(stats[label_idx, cv2.CC_STAT_AREA])
            regions.append(
                DiffRegion(
                    region_id=start_id + len(regions),
                    category=category,
                    x0=x0,
                    y0=y0,
                    x1=x0 + w,
                    y1=y0 + h,
                    pixel_count=area,
                    is_merged_block=False,
                )
            )
        return regions

    # Demasiadas regiones: agrupar por bloques espaciales solo para navegación,
    # conservando el 100% de los píxeles y sin mezclar categorías.
    ys, xs = np.nonzero(cat_mask_u8)
    by = ys // block_size
    bx = xs // block_size
    width_blocks = (cat_mask_u8.shape[1] + block_size - 1) // block_size
    block_keys = by * width_blocks + bx

    order = np.argsort(block_keys, kind="mergesort")
    sorted_keys = block_keys[order]
    sorted_ys = ys[order]
    sorted_xs = xs[order]

    split_indices = np.flatnonzero(np.diff(sorted_keys)) + 1
    starts = np.concatenate(([0], split_indices))
    ends = np.concatenate((split_indices, [len(sorted_keys)]))

    for s, e in zip(starts, ends):
        if _is_cancelled(cancel_event):
            return []
        block_xs = sorted_xs[s:e]
        block_ys = sorted_ys[s:e]
        x0 = int(block_xs.min())
        y0 = int(block_ys.min())
        x1 = int(block_xs.max()) + 1
        y1 = int(block_ys.max()) + 1
        regions.append(
            DiffRegion(
                region_id=start_id + len(regions),
                category=category,
                x0=x0,
                y0=y0,
                x1=x1,
                y1=y1,
                pixel_count=int(e - s),
                is_merged_block=True,
            )
        )

    return regions


def determine_audit_status(
    metadata_inconclusive: bool,
    authorized_pct: float,
    zone_mask_all_true: bool,
    category_counts: dict[PixelCategory, int],
) -> AuditStatus:
    """Determina el estado global según la prioridad estricta definida."""
    if metadata_inconclusive or zone_mask_all_true or authorized_pct >= 100.0:
        return AuditStatus.NO_CONCLUYENTE
    if category_counts.get(PixelCategory.OUT_ZONE_GT_T, 0) > 0:
        return AuditStatus.DIFERENCIAS_FUERA_DE_ZONA
    if category_counts.get(PixelCategory.OUT_ZONE_LE_T, 0) > 0:
        return AuditStatus.CAMBIOS_TENUES_FUERA_DE_ZONA
    if category_counts.get(PixelCategory.IN_ZONE_GT_T, 0) > 0:
        return AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA
    if category_counts.get(PixelCategory.IN_ZONE_LE_T, 0) > 0:
        return AuditStatus.DIFERENCIAS_BAJO_TOLERANCIA
    return AuditStatus.SIN_DIFERENCIAS


def compare_images(
    orig_rgba: np.ndarray,
    corr_rgba: np.ndarray,
    zones: Sequence[ZoneRect],
    tolerance: int = 0,
    metadata_comparison: Optional[MetadataComparison] = None,
    previous_zone_mask: Optional[np.ndarray] = None,
    cancel_event: Optional[threading.Event] = None,
) -> DiffResult:
    """Compara dos imágenes RGBA uint8 de iguales dimensiones y clasifica diferencias por zona."""
    if orig_rgba.ndim != 3 or orig_rgba.shape[2] != 4:
        raise ValueError(f"La imagen original debe ser RGBA (H, W, 4), recibido {orig_rgba.shape}.")
    if corr_rgba.ndim != 3 or corr_rgba.shape[2] != 4:
        raise ValueError(f"La imagen corregida debe ser RGBA (H, W, 4), recibido {corr_rgba.shape}.")
    if orig_rgba.shape != corr_rgba.shape:
        raise ValueError(
            f"Las dimensiones no coinciden: original {orig_rgba.shape[:2]} vs corregida {corr_rgba.shape[:2]}."
        )
    if orig_rgba.dtype != np.uint8 or corr_rgba.dtype != np.uint8:
        raise ValueError("Las imágenes deben ser uint8 (8 bits por canal).")
    if not (0 <= tolerance <= 255):
        raise ValueError(f"La tolerancia debe estar entre 0 y 255, recibido {tolerance}.")

    height, width = orig_rgba.shape[:2]
    total_pixels = width * height
    zone_mask = build_zone_mask(zones, width, height)
    authorized_pct = compute_authorized_percentage(zone_mask)
    zone_mask_all_true = bool(np.all(zone_mask))

    if _is_cancelled(cancel_event):
        return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)

    if previous_zone_mask is not None and previous_zone_mask.shape != zone_mask.shape:
        raise ValueError("Las máscaras deben tener las mismas dimensiones para comparar reclasificación.")

    # Cálculo por bandas horizontales para evitar arreglos int16 de varios GB en 80 MP
    category_map = np.zeros((height, width), dtype=np.uint8)
    invisible_rgb_diff_count = 0
    exact_diff_count = 0
    in_gt_count = 0
    out_gt_count = 0
    out_le_count = 0
    in_le_count = 0
    reclassified_pixels = 0
    zone_has_diff = [False] * len(zones)

    strip_h = 512
    for y0 in range(0, height, strip_h):
        if _is_cancelled(cancel_event):
            return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)
        y1 = min(height, y0 + strip_h)
        o_s = orig_rgba[y0:y1]
        c_s = corr_rgba[y0:y1]
        z_s = zone_mask[y0:y1]

        max_diff = np.abs(o_s.astype(np.int16) - c_s.astype(np.int16)).max(axis=2)
        both_alpha_zero = (o_s[:, :, 3] == 0) & (c_s[:, :, 3] == 0)
        invisible_rgb_diff_count += int(np.count_nonzero(both_alpha_zero & (max_diff > 0)))

        valid_s = (~both_alpha_zero) & (max_diff > 0)
        exact_diff_count += int(np.count_nonzero(valid_s))

        for idx, z in enumerate(zones):
            if zone_has_diff[idx]:
                continue
            ov0 = max(y0, z.y0)
            ov1 = min(y1, z.y1)
            if ov0 < ov1 and np.any(valid_s[ov0 - y0 : ov1 - y0, z.x0 : z.x1]):
                zone_has_diff[idx] = True

        if previous_zone_mask is not None:
            reclassified_pixels += int(
                np.count_nonzero(valid_s & (previous_zone_mask[y0:y1] ^ z_s))
            )

        gt_t = (~both_alpha_zero) & (max_diff > tolerance)
        m_in_gt = gt_t & z_s
        m_out_gt = gt_t & (~z_s)
        cat_s = category_map[y0:y1]
        cat_s[m_in_gt] = PixelCategory.IN_ZONE_GT_T
        cat_s[m_out_gt] = PixelCategory.OUT_ZONE_GT_T
        in_gt_count += int(np.count_nonzero(m_in_gt))
        out_gt_count += int(np.count_nonzero(m_out_gt))

        if tolerance > 0:
            le_t = valid_s & (max_diff <= tolerance)
            m_out_le = le_t & (~z_s)
            m_in_le = le_t & z_s
            cat_s[m_out_le] = PixelCategory.OUT_ZONE_LE_T
            cat_s[m_in_le] = PixelCategory.IN_ZONE_LE_T
            out_le_count += int(np.count_nonzero(m_out_le))
            in_le_count += int(np.count_nonzero(m_in_le))

    category_counts = {
        PixelCategory.IN_ZONE_GT_T: in_gt_count,
        PixelCategory.OUT_ZONE_GT_T: out_gt_count,
        PixelCategory.OUT_ZONE_LE_T: out_le_count,
        PixelCategory.IN_ZONE_LE_T: in_le_count,
    }

    if _is_cancelled(cancel_event):
        return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)

    # Agrupación por categoría (conectividad 8)
    regions: list[DiffRegion] = []
    for cat in (
        PixelCategory.OUT_ZONE_GT_T,
        PixelCategory.OUT_ZONE_LE_T,
        PixelCategory.IN_ZONE_GT_T,
        PixelCategory.IN_ZONE_LE_T,
    ):
        if _is_cancelled(cancel_event):
            return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)
        if category_counts[cat] == 0:
            continue
        cat_regions = _group_category_regions(
            (category_map == cat).astype(np.uint8),
            category=cat,
            start_id=len(regions) + 1,
            cancel_event=cancel_event,
        )
        regions.extend(cat_regions)

    if _is_cancelled(cancel_event):
        return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)

    # Avisos y estado
    warnings: list[str] = []
    meta_inconclusive = False
    if metadata_comparison is not None:
        meta_inconclusive = metadata_comparison.inconclusive
        warnings.extend(metadata_comparison.warnings)

    if zone_mask_all_true or authorized_pct >= 100.0:
        warnings.append("Las zonas autorizadas cubren el 100 % de la imagen: resultado No concluyente.")
    elif authorized_pct > 50.0:
        warnings.append(
            f"Las zonas autorizadas cubren el {authorized_pct:.2f} % de la imagen (> 50 %)."
        )

    zones_without_changes = [idx for idx, has_d in enumerate(zone_has_diff) if not has_d]
    if zones_without_changes:
        indices_str = ", ".join(f"#{i + 1}" for i in zones_without_changes)
        warnings.append(f"Zonas autorizadas sin cambios detectados: {indices_str}.")

    if invisible_rgb_diff_count > 0:
        warnings.append(
            f"{invisible_rgb_diff_count} píxeles con RGB distinto pero alfa 0 en ambas imágenes (no afecta el estado)."
        )

    if reclassified_pixels > 0:
        warnings.append(
            f"Se reclasificaron {reclassified_pixels} píxeles con diferencia tras editar las zonas."
        )

    status = determine_audit_status(
        metadata_inconclusive=meta_inconclusive,
        authorized_pct=authorized_pct,
        zone_mask_all_true=zone_mask_all_true,
        category_counts=category_counts,
    )

    return DiffResult(
        status=status,
        tolerance=tolerance,
        width=width,
        height=height,
        total_pixels=total_pixels,
        exact_diff_count=exact_diff_count,
        invisible_rgb_diff_count=invisible_rgb_diff_count,
        category_counts=category_counts,
        category_map=category_map,
        regions=regions,
        authorized_pct=authorized_pct,
        warnings=warnings,
        zones_without_changes=zones_without_changes,
        reclassified_pixels=reclassified_pixels,
        cancelled=False,
    )


def _cancelled_result(
    width: int,
    height: int,
    total_pixels: int,
    tolerance: int,
    authorized_pct: float,
) -> DiffResult:
    return DiffResult(
        status=AuditStatus.NO_CONCLUYENTE,
        tolerance=tolerance,
        width=width,
        height=height,
        total_pixels=total_pixels,
        exact_diff_count=0,
        invisible_rgb_diff_count=0,
        category_counts={
            PixelCategory.IN_ZONE_GT_T: 0,
            PixelCategory.OUT_ZONE_GT_T: 0,
            PixelCategory.OUT_ZONE_LE_T: 0,
            PixelCategory.IN_ZONE_LE_T: 0,
        },
        category_map=np.zeros((0, 0), dtype=np.uint8),
        regions=[],
        authorized_pct=authorized_pct,
        warnings=["Operación cancelada por el usuario."],
        cancelled=True,
    )
