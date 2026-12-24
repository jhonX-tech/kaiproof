"""Gestión de zonas autorizadas rectangulares y máscara binaria."""

from __future__ import annotations

from typing import Sequence

import numpy as np

from core.models import ZoneRect


def validate_zones(zones: Sequence[ZoneRect], width: int, height: int) -> None:
    """Valida que todos los rectángulos estén dentro de las dimensiones de la imagen."""
    if width <= 0 or height <= 0:
        raise ValueError(f"Dimensiones de imagen inválidas: {width}x{height}")
    for idx, z in enumerate(zones):
        if z.x1 > width or z.y1 > height:
            raise ValueError(
                f"La zona #{idx + 1} [{z.x0}, {z.x1}) x [{z.y0}, {z.y1}) "
                f"excede las dimensiones de la imagen ({width}x{height})."
            )


def build_zone_mask(zones: Sequence[ZoneRect], width: int, height: int) -> np.ndarray:
    """Construye la máscara binaria booleana (H, W) usando intervalos semiabiertos [x0, x1) y [y0, y1)."""
    validate_zones(zones, width, height)
    mask = np.zeros((height, width), dtype=bool)
    for z in zones:
        mask[z.y0 : z.y1, z.x0 : z.x1] = True
    return mask


def compute_authorized_percentage(zone_mask: np.ndarray) -> float:
    """Calcula el porcentaje de área cubierta por las zonas autorizadas."""
    total = zone_mask.size
    if total == 0:
        return 0.0
    authorized = int(np.count_nonzero(zone_mask))
    return (authorized / total) * 100.0


def find_zones_without_changes(
    zones: Sequence[ZoneRect],
    diff_mask: np.ndarray,
) -> list[int]:
    """Devuelve los índices (base 0) de las zonas autorizadas que no contienen píxeles con diferencias."""
    empty_zones: list[int] = []
    for idx, z in enumerate(zones):
        if not np.any(diff_mask[z.y0 : z.y1, z.x0 : z.x1]):
            empty_zones.append(idx)
    return empty_zones


def count_reclassified_pixels(
    diff_mask: np.ndarray,
    previous_zone_mask: np.ndarray,
    new_zone_mask: np.ndarray,
) -> int:
    """Cuenta cuántos píxeles con diferencia cambiaron entre dentro/fuera tras editar zonas."""
    if previous_zone_mask.shape != new_zone_mask.shape or diff_mask.shape != new_zone_mask.shape:
        raise ValueError("Las máscaras deben tener las mismas dimensiones para comparar reclasificación.")
    changed_membership = previous_zone_mask ^ new_zone_mask
    return int(np.count_nonzero(diff_mask & changed_membership))
