"""Pruebas generativas contra una referencia píxel a píxel en Python puro."""

from __future__ import annotations

import random

import numpy as np

from core.diff_engine import compare_images
from core.models import AuditStatus, PixelCategory, ZoneRect


def _naive_pixel_reference(
    orig: np.ndarray,
    corr: np.ndarray,
    zones: list[ZoneRect],
    tolerance: int,
) -> tuple[int, int, dict[PixelCategory, int], np.ndarray, AuditStatus]:
    h, w = orig.shape[:2]
    zone_mask = [[False] * w for _ in range(h)]
    for z in zones:
        for y in range(z.y0, z.y1):
            for x in range(z.x0, z.x1):
                zone_mask[y][x] = True

    exact_count = 0
    invisible_rgb = 0
    counts = {
        PixelCategory.IN_ZONE_GT_T: 0,
        PixelCategory.OUT_ZONE_GT_T: 0,
        PixelCategory.OUT_ZONE_LE_T: 0,
        PixelCategory.IN_ZONE_LE_T: 0,
    }
    cat_map = np.zeros((h, w), dtype=np.uint8)
    all_authorized = True

    for y in range(h):
        for x in range(w):
            in_z = zone_mask[y][x]
            if not in_z:
                all_authorized = False

            o_r, o_g, o_b, o_a = (int(orig[y, x, c]) for c in range(4))
            c_r, c_g, c_b, c_a = (int(corr[y, x, c]) for c in range(4))
            mag = max(abs(o_r - c_r), abs(o_g - c_g), abs(o_b - c_b), abs(o_a - c_a))

            if o_a == 0 and c_a == 0:
                if mag > 0:
                    invisible_rgb += 1
                continue

            if mag > 0:
                exact_count += 1
                if mag > tolerance:
                    cat = PixelCategory.IN_ZONE_GT_T if in_z else PixelCategory.OUT_ZONE_GT_T
                else:
                    cat = PixelCategory.IN_ZONE_LE_T if in_z else PixelCategory.OUT_ZONE_LE_T
                counts[cat] += 1
                cat_map[y, x] = int(cat)

    if all_authorized:
        status = AuditStatus.NO_CONCLUYENTE
    elif counts[PixelCategory.OUT_ZONE_GT_T] > 0:
        status = AuditStatus.DIFERENCIAS_FUERA_DE_ZONA
    elif counts[PixelCategory.OUT_ZONE_LE_T] > 0:
        status = AuditStatus.CAMBIOS_TENUES_FUERA_DE_ZONA
    elif counts[PixelCategory.IN_ZONE_GT_T] > 0:
        status = AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA
    elif counts[PixelCategory.IN_ZONE_LE_T] > 0:
        status = AuditStatus.DIFERENCIAS_BAJO_TOLERANCIA
    else:
        status = AuditStatus.SIN_DIFERENCIAS

    return exact_count, invisible_rgb, counts, cat_map, status


def test_generative_against_pixel_reference() -> None:
    rng = random.Random(20261223)
    np_rng = np.random.default_rng(20261223)

    for _ in range(30):
        w = rng.randint(4, 24)
        h = rng.randint(4, 24)
        orig = np_rng.integers(0, 256, size=(h, w, 4), dtype=np.uint8)
        corr = orig.copy()

        # Inyectar algunas diferencias aleatorias y ceros de alfa
        for _ in range(rng.randint(0, w * h // 2)):
            rx = rng.randrange(w)
            ry = rng.randrange(h)
            corr[ry, rx] = np_rng.integers(0, 256, size=4, dtype=np.uint8)
        for _ in range(rng.randint(0, 5)):
            rx = rng.randrange(w)
            ry = rng.randrange(h)
            orig[ry, rx, 3] = 0
            corr[ry, rx, 3] = 0

        zones: list[ZoneRect] = []
        for _ in range(rng.randint(0, 4)):
            x0 = rng.randint(0, w - 1)
            y0 = rng.randint(0, h - 1)
            x1 = rng.randint(x0 + 1, w)
            y1 = rng.randint(y0 + 1, h)
            zones.append(ZoneRect(x0, y0, x1, y1))

        tolerance = rng.choice([0, 1, 5, 25, 255])

        ref_exact, ref_inv, ref_counts, ref_map, ref_status = _naive_pixel_reference(
            orig, corr, zones, tolerance
        )
        res = compare_images(orig, corr, zones=zones, tolerance=tolerance)

        assert res.exact_diff_count == ref_exact
        assert res.invisible_rgb_diff_count == ref_inv
        assert res.category_counts == ref_counts
        assert res.status == ref_status
        assert np.array_equal(res.category_map, ref_map)

        # Verificar que las regiones agrupadas conservan el 100% de los píxeles por categoría
        for cat in (
            PixelCategory.IN_ZONE_GT_T,
            PixelCategory.OUT_ZONE_GT_T,
            PixelCategory.OUT_ZONE_LE_T,
            PixelCategory.IN_ZONE_LE_T,
        ):
            cat_region_sum = sum(r.pixel_count for r in res.regions if r.category == cat)
            assert cat_region_sum == res.category_counts[cat]
