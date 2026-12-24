"""Pruebas del motor de comparación, zonas, estados, tolerancia y agrupación."""

from __future__ import annotations

import threading

import numpy as np
import pytest

from core.diff_engine import _group_category_regions, compare_images
from core.models import AuditStatus, MetadataComparison, PixelCategory, ZoneRect
from core.zones import build_zone_mask


def _blank_rgba(w: int = 10, h: int = 10, color=(100, 100, 100, 255)) -> np.ndarray:
    arr = np.zeros((h, w, 4), dtype=np.uint8)
    arr[:, :] = color
    return arr


def test_half_open_zone_intervals() -> None:
    mask = build_zone_mask([ZoneRect(2, 3, 5, 6)], width=10, height=10)
    assert mask[3, 2]
    assert mask[5, 4]
    assert not mask[3, 5]  # x1 excluido
    assert not mask[6, 2]  # y1 excluido
    assert int(np.count_nonzero(mask)) == 3 * 3


def test_exact_mode_and_invisible_rgb_alpha_zero() -> None:
    orig = _blank_rgba(8, 8, (10, 20, 30, 0))
    corr = orig.copy()
    corr[1, 1] = (200, 50, 10, 0)  # ambos alfa == 0, RGB distinto -> se informa aparte, no afecta estado

    res = compare_images(orig, corr, zones=[], tolerance=0)
    assert res.status == AuditStatus.SIN_DIFERENCIAS
    assert res.exact_diff_count == 0
    assert res.invisible_rgb_diff_count == 1
    assert res.category_map[1, 1] == PixelCategory.NONE


def test_alpha_difference_uses_max_channel_magnitude() -> None:
    orig = _blank_rgba(6, 6, (100, 100, 100, 250))
    corr = orig.copy()
    corr[2, 2] = (100, 100, 100, 253)  # |ΔA| = 3

    res_t0 = compare_images(orig, corr, zones=[ZoneRect(0, 0, 3, 3)], tolerance=0)
    assert res_t0.status == AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA
    assert res_t0.exact_diff_count == 1
    assert res_t0.category_map[2, 2] == PixelCategory.IN_ZONE_GT_T

    res_t5 = compare_images(orig, corr, zones=[ZoneRect(0, 0, 3, 3)], tolerance=5)
    assert res_t5.status == AuditStatus.DIFERENCIAS_BAJO_TOLERANCIA
    assert res_t5.exact_diff_count == 1  # Regla 6: conteo exacto siempre calculado
    assert res_t5.category_map[2, 2] == PixelCategory.IN_ZONE_LE_T


def test_gt_t_inside_and_le_t_outside_gives_state_3() -> None:
    """Prueba obligatoria: cambio > T dentro y cambio 1..T fuera debe dar el estado 3."""
    orig = _blank_rgba(10, 10, (100, 100, 100, 255))
    corr = orig.copy()

    zone = ZoneRect(0, 0, 4, 4)
    corr[1, 1] = (120, 100, 100, 255)  # Dentro, Δ=20 > T(5) -> IN_ZONE_GT_T
    corr[8, 8] = (103, 100, 100, 255)  # Fuera, Δ=3 en 1..T(5) -> OUT_ZONE_LE_T

    res = compare_images(orig, corr, zones=[zone], tolerance=5)
    assert res.status == AuditStatus.CAMBIOS_TENUES_FUERA_DE_ZONA
    assert res.category_map[1, 1] == PixelCategory.IN_ZONE_GT_T
    assert res.category_map[8, 8] == PixelCategory.OUT_ZONE_LE_T
    assert res.exact_diff_count == 2


def test_state_priority_order_all_six_states() -> None:
    orig = _blank_rgba(10, 10, (50, 50, 50, 255))
    zone = ZoneRect(0, 0, 4, 4)

    # 6. Sin diferencias
    res6 = compare_images(orig, orig.copy(), zones=[zone], tolerance=5)
    assert res6.status == AuditStatus.SIN_DIFERENCIAS

    # 5. Solo 1..T dentro
    c5 = orig.copy()
    c5[1, 1] = (52, 50, 50, 255)
    res5 = compare_images(orig, c5, zones=[zone], tolerance=5)
    assert res5.status == AuditStatus.DIFERENCIAS_BAJO_TOLERANCIA

    # 4. > T dentro y nada fuera
    c4 = c5.copy()
    c4[2, 2] = (70, 50, 50, 255)
    res4 = compare_images(orig, c4, zones=[zone], tolerance=5)
    assert res4.status == AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA

    # 3. 1..T fuera (y > T dentro)
    c3 = c4.copy()
    c3[7, 7] = (53, 50, 50, 255)
    res3 = compare_images(orig, c3, zones=[zone], tolerance=5)
    assert res3.status == AuditStatus.CAMBIOS_TENUES_FUERA_DE_ZONA

    # 2. > T fuera (y 1..T fuera, > T dentro)
    c2 = c3.copy()
    c2[8, 8] = (90, 50, 50, 255)
    res2 = compare_images(orig, c2, zones=[zone], tolerance=5)
    assert res2.status == AuditStatus.DIFERENCIAS_FUERA_DE_ZONA

    # 1. No concluyente (metadatos discrepantes)
    res1 = compare_images(
        orig,
        c2,
        zones=[zone],
        tolerance=5,
        metadata_comparison=MetadataComparison(inconclusive=True, warnings=["Discrepancia"]),
    )
    assert res1.status == AuditStatus.NO_CONCLUYENTE


def test_zone_coverage_warnings_and_reclassification() -> None:
    orig = _blank_rgba(10, 10, (50, 50, 50, 255))
    corr = orig.copy()
    corr[0, 0] = (60, 50, 50, 255)

    # > 50% (60%)
    res_60 = compare_images(orig, corr, zones=[ZoneRect(0, 0, 6, 10), ZoneRect(8, 8, 10, 10)])
    assert res_60.authorized_pct > 50.0
    assert any("> 50 %" in w for w in res_60.warnings)
    assert res_60.zones_without_changes == [1]  # segunda zona sin cambios

    # 100% -> No concluyente
    res_100 = compare_images(orig, corr, zones=[ZoneRect(0, 0, 10, 10)])
    assert res_100.status == AuditStatus.NO_CONCLUYENTE

    # Reclasificación tras editar zonas
    prev_mask = build_zone_mask([ZoneRect(0, 0, 5, 5)], 10, 10)
    res_reclass = compare_images(orig, corr, zones=[ZoneRect(1, 1, 5, 5)], previous_zone_mask=prev_mask)
    assert res_reclass.reclassified_pixels == 1


def test_8_connectivity_and_block_merge_preserves_all_pixels() -> None:
    # Dos píxeles en diagonal -> 1 sola región por conectividad de 8
    orig = _blank_rgba(10, 10, (0, 0, 0, 255))
    corr = orig.copy()
    corr[1, 1] = (10, 0, 0, 255)
    corr[2, 2] = (10, 0, 0, 255)
    res = compare_images(orig, corr, zones=[], tolerance=0)
    assert len(res.regions) == 1
    assert res.regions[0].pixel_count == 2

    # Demasiadas regiones -> agrupa por bloques sin perder ningún píxel
    mask = np.zeros((40, 40), dtype=np.uint8)
    for y in range(0, 40, 2):
        for x in range(0, 40, 2):
            mask[y, x] = 1
    regions = _group_category_regions(
        mask, category=PixelCategory.OUT_ZONE_GT_T, start_id=1, block_size=16, max_regions=10
    )
    assert all(r.is_merged_block for r in regions)
    assert sum(r.pixel_count for r in regions) == int(np.count_nonzero(mask))


def test_cancellation_returns_cleanly() -> None:
    orig = _blank_rgba(20, 20)
    corr = orig.copy()
    ev = threading.Event()
    ev.set()
    res = compare_images(orig, corr, zones=[], cancel_event=ev)
    assert res.cancelled is True
