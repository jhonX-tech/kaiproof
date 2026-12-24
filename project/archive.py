"""Persistencia atómica y segura de proyectos .kaiproof (ZIP versionado con SHA-256)."""

from __future__ import annotations

import hashlib
import io
import json
import os
import tempfile
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any, Sequence

import numpy as np
from PIL import Image

from core.models import DiffResult, PixelCategory, ReviewState, ZoneRect
from core.zones import build_zone_mask

SCHEMA_VERSION = "0.1"
ALLOWED_ENTRIES = frozenset({"project.json", "original.png", "corrected.png", "mask.png"})


class KaiproofArchiveError(ValueError):
    """Error al leer, validar o escribir un archivo .kaiproof."""


@dataclass
class LoadedProject:
    """Datos cargados desde un archivo .kaiproof."""

    manifest: dict[str, Any]
    original_bytes: bytes
    corrected_bytes: bytes
    mask_array: np.ndarray
    zones: list[ZoneRect]
    tolerance: int
    region_states: dict[int, ReviewState]


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _validate_zip_entry_name(name: str) -> None:
    """Protección contra rutas maliciosas (Zip Slip, rutas absolutas, traversals)."""
    if not name or name.startswith(("/", "\\")) or ":" in name:
        raise KaiproofArchiveError(f"Ruta maliciosa detectada en .kaiproof: '{name}'")
    normalized = name.replace("\\", "/")
    parts = PurePosixPath(normalized).parts
    if ".." in parts:
        raise KaiproofArchiveError(f"Ruta traversal '..' detectada en .kaiproof: '{name}'")
    if normalized not in ALLOWED_ENTRIES:
        raise KaiproofArchiveError(f"Entrada no permitida en .kaiproof: '{name}'")


def save_kaiproof(
    target_path: str | Path,
    orig_path: str | Path,
    corr_path: str | Path,
    zones: Sequence[ZoneRect],
    tolerance: int,
    diff_result: DiffResult,
) -> Path:
    """Guarda el proyecto .kaiproof de forma atómica con copias exactas e integridad SHA-256."""
    target = Path(target_path)
    resolved_target = target.resolve()
    if resolved_target in {Path(orig_path).resolve(), Path(corr_path).resolve()}:
        raise KaiproofArchiveError(
            "Bloqueado: no se permite sobrescribir ninguna de las imágenes originales."
        )
    orig_bytes = Path(orig_path).read_bytes()
    corr_bytes = Path(corr_path).read_bytes()

    zone_mask = build_zone_mask(zones, diff_result.width, diff_result.height)
    mask_u8 = (zone_mask.astype(np.uint8) * 255)
    mask_buf = io.BytesIO()
    Image.fromarray(mask_u8, mode="L").save(mask_buf, format="PNG")
    mask_bytes = mask_buf.getvalue()

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "tolerance": tolerance,
        "width": diff_result.width,
        "height": diff_result.height,
        "status": diff_result.status.value,
        "exact_diff_count": diff_result.exact_diff_count,
        "invisible_rgb_diff_count": diff_result.invisible_rgb_diff_count,
        "authorized_pct": diff_result.authorized_pct,
        "category_counts": {cat.name: count for cat, count in diff_result.category_counts.items()},
        "sha256": {
            "original": _sha256_bytes(orig_bytes),
            "corrected": _sha256_bytes(corr_bytes),
            "mask": _sha256_bytes(mask_bytes),
        },
        "zones": [
            {"x0": z.x0, "y0": z.y0, "x1": z.x1, "y1": z.y1, "label": z.label}
            for z in zones
        ],
        "region_states": {
            str(r.region_id): r.review_state.value for r in diff_result.regions
        },
        "warnings": list(diff_result.warnings),
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".kaiproof_tmp_", suffix=".zip", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        with zipfile.ZipFile(tmp_path, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("project.json", manifest_bytes)
            zf.writestr("original.png", orig_bytes)
            zf.writestr("corrected.png", corr_bytes)
            zf.writestr("mask.png", mask_bytes)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return target


def load_kaiproof(archive_path: str | Path) -> LoadedProject:
    """Abre un archivo .kaiproof validando rutas, esquema e integridad SHA-256."""
    p = Path(archive_path)
    if not p.is_file():
        raise KaiproofArchiveError(f"El archivo .kaiproof no existe: {p}")

    try:
        with zipfile.ZipFile(p, mode="r") as zf:
            names = [info.filename for info in zf.infolist()]
            for name in names:
                _validate_zip_entry_name(name)

            missing = ALLOWED_ENTRIES - set(names)
            if missing:
                raise KaiproofArchiveError(
                    f"Archivo .kaiproof incompleto, faltan entradas: {sorted(missing)}"
                )

            manifest = json.loads(zf.read("project.json").decode("utf-8"))
            if manifest.get("schema_version") != SCHEMA_VERSION:
                raise KaiproofArchiveError(
                    f"Versión de esquema no soportada: {manifest.get('schema_version')}"
                )

            orig_bytes = zf.read("original.png")
            corr_bytes = zf.read("corrected.png")
            mask_bytes = zf.read("mask.png")
    except zipfile.BadZipFile as exc:
        raise KaiproofArchiveError(f"El archivo .kaiproof no es un ZIP válido: {exc}") from exc

    hashes = manifest.get("sha256", {})
    if _sha256_bytes(orig_bytes) != hashes.get("original"):
        raise KaiproofArchiveError("Fallo de integridad SHA-256 en original.png.")
    if _sha256_bytes(corr_bytes) != hashes.get("corrected"):
        raise KaiproofArchiveError("Fallo de integridad SHA-256 en corrected.png.")
    if _sha256_bytes(mask_bytes) != hashes.get("mask"):
        raise KaiproofArchiveError("Fallo de integridad SHA-256 en mask.png.")

    with Image.open(io.BytesIO(mask_bytes)) as m_img:
        mask_arr = np.asarray(m_img.convert("L"), dtype=np.uint8) > 0

    zones = [
        ZoneRect(
            x0=int(z["x0"]),
            y0=int(z["y0"]),
            x1=int(z["x1"]),
            y1=int(z["y1"]),
            label=str(z.get("label", "")),
        )
        for z in manifest.get("zones", [])
    ]

    region_states: dict[int, ReviewState] = {}
    for k, v in manifest.get("region_states", {}).items():
        region_states[int(k)] = ReviewState(v)

    return LoadedProject(
        manifest=manifest,
        original_bytes=orig_bytes,
        corrected_bytes=corr_bytes,
        mask_array=mask_arr,
        zones=zones,
        tolerance=int(manifest.get("tolerance", 0)),
        region_states=region_states,
    )
