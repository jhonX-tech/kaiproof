"""Modelos de datos, constantes y enumeraciones del núcleo KaiProof."""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum, IntEnum
from typing import Optional

import numpy as np

# Versión única de la aplicación
APP_VERSION: str = "0.2.1"

# Límites de entrada y memoria (ajustados tras medir P18: 1.41 GiB y P19: 4.49 GiB pico)
MAX_MEGAPIXELS: int = 80_000_000
RAM_BYTES_PER_PIXEL: int = 50
RAM_RESERVE_BYTES: int = 1024 * 1024 * 1024  # 1 GiB

# Límite de regiones por categoría antes de agrupar por bloques para navegación
MAX_REGIONS_PER_CATEGORY: int = 500
REGION_BLOCK_SIZE: int = 64

# Frase obligatoria en informes (regla invariable)
REPORT_DISCLAIMER: str = (
    "Este informe no aprueba el diseño. No revisa ortografía, contenido ni preparación para imprenta"
)


class PixelCategory(IntEnum):
    """Categorías excluyentes de píxel en el mapa de diferencias."""

    NONE = 0
    IN_ZONE_GT_T = 1   # Verde: dentro de zona, diferencia > T
    OUT_ZONE_GT_T = 2  # Rojo: fuera de zona, diferencia > T
    OUT_ZONE_LE_T = 3  # Amarillo con rayas: fuera de zona, diferencia 1..T
    IN_ZONE_LE_T = 4   # Amarillo con puntos: dentro de zona, diferencia 1..T


class AuditStatus(str, Enum):
    """Estados globales de auditoría en orden estricto de prioridad."""

    NO_CONCLUYENTE = "No concluyente"
    DIFERENCIAS_FUERA_DE_ZONA = "Diferencias fuera de zona"
    CAMBIOS_TENUES_FUERA_DE_ZONA = "Cambios tenues fuera de zona"
    SOLO_DIFERENCIAS_DENTRO_DE_ZONA = "Solo diferencias dentro de zona"
    DIFERENCIAS_BAJO_TOLERANCIA = "Diferencias solo bajo la tolerancia"
    SIN_DIFERENCIAS = "Sin diferencias detectadas"


class ReviewState(str, Enum):
    """Estado de revisión de una región en la interfaz."""

    PENDIENTE = "pendiente"
    REVISADA = "revisada"
    CORREGIR = "corregir"


@dataclass(frozen=True)
class ZoneRect:
    """Rectángulo de zona autorizada en intervalos semiabiertos [x0, x1) y [y0, y1)."""

    x0: int
    y0: int
    x1: int
    y1: int
    label: str = ""

    def __post_init__(self) -> None:
        if self.x0 < 0 or self.y0 < 0:
            raise ValueError(f"Las coordenadas de zona no pueden ser negativas: ({self.x0}, {self.y0})")
        if self.x1 <= self.x0 or self.y1 <= self.y0:
            raise ValueError(
                f"Zona vacía o invertida: [{self.x0}, {self.x1}) x [{self.y0}, {self.y1})"
            )

    @property
    def width(self) -> int:
        return self.x1 - self.x0

    @property
    def height(self) -> int:
        return self.y1 - self.y0

    @property
    def area(self) -> int:
        return self.width * self.height


@dataclass
class PngMetadata:
    """Metadatos extraídos de chunks PNG antes de la decodificación."""

    width: int
    height: int
    bit_depth: int
    color_type: int
    interlace: int
    sha256: str
    file_size: int
    chunks_present: list[str] = field(default_factory=list)
    conversions: list[str] = field(default_factory=list)
    iccp_name: Optional[str] = None
    iccp_profile: Optional[bytes] = None
    srgb_intent: Optional[int] = None
    gama: Optional[int] = None
    chrm: Optional[tuple[int, ...]] = None
    exif_orientation: int = 1
    has_exif_chunk: bool = False
    has_exif_orientation_tag: bool = False

    @property
    def pixel_count(self) -> int:
        return self.width * self.height

    @property
    def has_any_color_tag(self) -> bool:
        return (
            self.iccp_profile is not None
            or self.srgb_intent is not None
            or self.gama is not None
            or self.chrm is not None
        )


@dataclass
class MetadataComparison:
    """Resultado de comparar metadatos entre imagen original y corregida."""

    inconclusive: bool
    warnings: list[str] = field(default_factory=list)
    differences: list[tuple[str, str, str]] = field(default_factory=list)
    active_color_space: str = "sin_etiqueta"


@dataclass
class DiffRegion:
    """Región agrupada de diferencias de una única categoría."""

    region_id: int
    category: PixelCategory
    x0: int
    y0: int
    x1: int
    y1: int
    pixel_count: int
    is_merged_block: bool = False
    review_state: ReviewState = ReviewState.PENDIENTE


@dataclass
class DiffResult:
    """Resultado completo de la comparación píxel a píxel y clasificación por zonas."""

    status: AuditStatus
    tolerance: int
    width: int
    height: int
    total_pixels: int
    exact_diff_count: int
    invisible_rgb_diff_count: int
    category_counts: dict[PixelCategory, int]
    category_map: np.ndarray
    regions: list[DiffRegion]
    authorized_pct: float
    warnings: list[str] = field(default_factory=list)
    zones_without_changes: list[int] = field(default_factory=list)
    reclassified_pixels: int = 0
    cancelled: bool = False
