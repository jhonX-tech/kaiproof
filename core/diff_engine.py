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
    count_reclassified_pixels,
    find_zones_without_changes,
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

    # Cálculo exacto en int16 para evitar desbordamiento
    abs_diff = np.abs(orig_rgba.astype(np.int16) - corr_rgba.astype(np.int16))
    max_diff = abs_diff.max(axis=2)

    both_alpha_zero = (orig_rgba[:, :, 3] == 0) & (corr_rgba[:, :, 3] == 0)
    invisible_rgb_diff_count = int(np.count_nonzero(both_alpha_zero & (max_diff > 0)))

    valid_diff = (~both_alpha_zero) & (max_diff > 0)
    exact_diff_count = int(np.count_nonzero(valid_diff))

    if _is_cancelled(cancel_event):
        return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)

    gt_t = (~both_alpha_zero) & (max_diff > tolerance)
    if tolerance > 0:
        le_t = (~both_alpha_zero) & (max_diff >= 1) & (max_diff <= tolerance)
    else:
        le_t = np.zeros((height, width), dtype=bool)

    category_map = np.zeros((height, width), dtype=np.uint8)
    m_in_gt = gt_t & zone_mask
    m_out_gt = gt_t & (~zone_mask)
    m_out_le = le_t & (~zone_mask)
    m_in_le = le_t & zone_mask

    category_map[m_in_gt] = PixelCategory.IN_ZONE_GT_T
    category_map[m_out_gt] = PixelCategory.OUT_ZONE_GT_T
    category_map[m_out_le] = PixelCategory.OUT_ZONE_LE_T
    category_map[m_in_le] = PixelCategory.IN_ZONE_LE_T

    category_counts = {
        PixelCategory.IN_ZONE_GT_T: int(np.count_nonzero(m_in_gt)),
        PixelCategory.OUT_ZONE_GT_T: int(np.count_nonzero(m_out_gt)),
        PixelCategory.OUT_ZONE_LE_T: int(np.count_nonzero(m_out_le)),
        PixelCategory.IN_ZONE_LE_T: int(np.count_nonzero(m_in_le)),
    }

    if _is_cancelled(cancel_event):
        return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)

    # Agrupación por categoría (conectividad 8)
    regions: list[DiffRegion] = []
    category_masks = [
        (PixelCategory.OUT_ZONE_GT_T, m_out_gt),
        (PixelCategory.OUT_ZONE_LE_T, m_out_le),
        (PixelCategory.IN_ZONE_GT_T, m_in_gt),
        (PixelCategory.IN_ZONE_LE_T, m_in_le),
    ]
    for cat, mask in category_masks:
        if _is_cancelled(cancel_event):
            return _cancelled_result(width, height, total_pixels, tolerance, authorized_pct)
        cat_regions = _group_category_regions(
            mask.astype(np.uint8),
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

    zones_without_changes = find_zones_without_changes(zones, valid_diff)
    if zones_without_changes:
        indices_str = ", ".join(f"#{i + 1}" for i in zones_without_changes)
        warnings.append(f"Zonas autorizadas sin cambios detectados: {indices_str}.")

    if invisible_rgb_diff_count > 0:
        warnings.append(
            f"{invisible_rgb_diff_count} píxeles con RGB distinto pero alfa 0 en ambas imágenes (no afecta el estado)."
        )

    reclassified_pixels = 0
    if previous_zone_mask is not None:
        reclassified_pixels = count_reclassified_pixels(valid_diff, previous_zone_mask, zone_mask)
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
