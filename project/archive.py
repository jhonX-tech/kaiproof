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
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_ENTRY_UNCOMPRESSED_BYTES = 256 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
_PNG_SIG = b"\x89PNG\r\n\x1a\n"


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
    sources: dict[str, str] | None = None,
    protected_paths: Sequence[str | Path] = (),
) -> Path:
    """Guarda el proyecto .kaiproof de forma atómica con copias exactas e integridad SHA-256."""
    target = Path(target_path)
    resolved_target = target.resolve()
    protected = {
        Path(p).resolve()
        for p in (orig_path, corr_path, *protected_paths)
        if p is not None
    }
    if resolved_target in protected:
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
        "source_sha256": sources or {},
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


def _read_zip_entry_bounded(zf: zipfile.ZipFile, name: str, max_bytes: int) -> bytes:
    """Lee una entrada ZIP con cota estricta para prevenir bombas de descompresión."""
    info = zf.getinfo(name)
    if info.file_size > max_bytes:
        raise KaiproofArchiveError(f"Entrada '{name}' excede el tamaño máximo permitido.")
    chunks: list[bytes] = []
    total = 0
    with zf.open(info, mode="r") as stream:
        while True:
            chunk = stream.read(1024 * 1024)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise KaiproofArchiveError(f"Entrada '{name}' excede el tamaño máximo al descomprimir.")
            chunks.append(chunk)
    return b"".join(chunks)


def _verify_png_bytes(data: bytes, name: str) -> tuple[int, int]:
    """Verifica firma y cabecera PNG sin decodificar todos los píxeles y devuelve (w, h)."""
    if not data.startswith(_PNG_SIG):
        raise KaiproofArchiveError(f"La entrada '{name}' no es un PNG válido.")
    with Image.open(io.BytesIO(data)) as img:
        img.verify()
    with Image.open(io.BytesIO(data)) as img:
        return img.size


def _require_int(val: Any, label: str) -> int:
    if isinstance(val, bool) or not isinstance(val, int):
        raise KaiproofArchiveError(f"Campo entero inválido en project.json: {label}")
    return val


def load_kaiproof(archive_path: str | Path) -> LoadedProject:
    """Abre un .kaiproof; cualquier dato inválido se informa como KaiproofArchiveError."""
    try:
        project = _read_kaiproof(archive_path)
        height, width = project.mask_array.shape
        build_zone_mask(project.zones, width, height)
        if not 0 <= project.tolerance <= 255:
            raise KaiproofArchiveError("Tolerancia fuera de rango (0-255).")
        return project
    except KaiproofArchiveError:
        raise
    except Exception as exc:
        raise KaiproofArchiveError(f"Proyecto .kaiproof dañado: {exc}") from exc


def _read_kaiproof(archive_path: str | Path) -> LoadedProject:
    """Abre un archivo .kaiproof validando rutas, duplicados, cotas, esquema e integridad SHA-256."""
    p = Path(archive_path)
    if not p.is_file():
        raise KaiproofArchiveError(f"El archivo .kaiproof no existe: {p}")

    try:
        with zipfile.ZipFile(p, mode="r") as zf:
            infos = zf.infolist()
            names = [info.filename for info in infos]
            for name in names:
                _validate_zip_entry_name(name)

            if len(names) != len(set(names)):
                raise KaiproofArchiveError("Archivo .kaiproof inválido: contiene entradas duplicadas.")

            missing = ALLOWED_ENTRIES - set(names)
            if missing:
                raise KaiproofArchiveError(
                    f"Archivo .kaiproof incompleto, faltan entradas: {sorted(missing)}"
                )

            total_declared = sum(max(0, info.file_size) for info in infos)
            if total_declared > MAX_TOTAL_UNCOMPRESSED_BYTES:
                raise KaiproofArchiveError("Archivo .kaiproof excede el límite máximo descomprimido.")

            manifest_bytes = _read_zip_entry_bounded(zf, "project.json", MAX_MANIFEST_BYTES)
            manifest = json.loads(manifest_bytes.decode("utf-8"))
            if not isinstance(manifest, dict):
                raise KaiproofArchiveError("El manifiesto project.json debe ser un objeto JSON.")
            if manifest.get("schema_version") != SCHEMA_VERSION:
                raise KaiproofArchiveError(
                    f"Versión de esquema no soportada: {manifest.get('schema_version')}"
                )

            orig_bytes = _read_zip_entry_bounded(zf, "original.png", MAX_ENTRY_UNCOMPRESSED_BYTES)
            corr_bytes = _read_zip_entry_bounded(zf, "corrected.png", MAX_ENTRY_UNCOMPRESSED_BYTES)
            mask_bytes = _read_zip_entry_bounded(zf, "mask.png", MAX_ENTRY_UNCOMPRESSED_BYTES)
            if len(manifest_bytes) + len(orig_bytes) + len(corr_bytes) + len(mask_bytes) > MAX_TOTAL_UNCOMPRESSED_BYTES:
                raise KaiproofArchiveError("Archivo .kaiproof excede el límite máximo descomprimido.")
    except zipfile.BadZipFile as exc:
        raise KaiproofArchiveError(f"El archivo .kaiproof no es un ZIP válido: {exc}") from exc

    hashes = manifest.get("sha256")
    if not isinstance(hashes, dict):
        raise KaiproofArchiveError("Campo 'sha256' inválido en project.json.")
    if _sha256_bytes(orig_bytes) != hashes.get("original"):
        raise KaiproofArchiveError("Fallo de integridad SHA-256 en original.png.")
    if _sha256_bytes(corr_bytes) != hashes.get("corrected"):
        raise KaiproofArchiveError("Fallo de integridad SHA-256 en corrected.png.")
    if _sha256_bytes(mask_bytes) != hashes.get("mask"):
        raise KaiproofArchiveError("Fallo de integridad SHA-256 en mask.png.")

    src_sha = manifest.get("source_sha256")
    if src_sha is not None:
        if not isinstance(src_sha, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in src_sha.items()
        ):
            raise KaiproofArchiveError("Campo 'source_sha256' inválido en project.json.")

    orig_size = _verify_png_bytes(orig_bytes, "original.png")
    corr_size = _verify_png_bytes(corr_bytes, "corrected.png")
    mask_size = _verify_png_bytes(mask_bytes, "mask.png")
    if orig_size != corr_size or orig_size != mask_size:
        raise KaiproofArchiveError(
            f"Dimensiones inconsistentes dentro de .kaiproof: {orig_size}, {corr_size}, {mask_size}."
        )

    with Image.open(io.BytesIO(mask_bytes)) as m_img:
        mask_arr = np.asarray(m_img.convert("L"), dtype=np.uint8) > 0

    raw_zones = manifest.get("zones", [])
    if not isinstance(raw_zones, list):
        raise KaiproofArchiveError("Campo 'zones' inválido en project.json.")
    zones: list[ZoneRect] = []
    for z in raw_zones:
        if not isinstance(z, dict):
            raise KaiproofArchiveError("Entrada de zona inválida en project.json.")
        zones.append(
            ZoneRect(
                x0=_require_int(z.get("x0"), "zones.x0"),
                y0=_require_int(z.get("y0"), "zones.y0"),
                x1=_require_int(z.get("x1"), "zones.x1"),
                y1=_require_int(z.get("y1"), "zones.y1"),
                label=str(z.get("label", "")),
            )
        )

    raw_states = manifest.get("region_states", {})
    if not isinstance(raw_states, dict):
        raise KaiproofArchiveError("Campo 'region_states' inválido en project.json.")
    region_states: dict[int, ReviewState] = {}
    for k, v in raw_states.items():
        region_states[int(k)] = ReviewState(v)

    tolerance = _require_int(manifest.get("tolerance", 0), "tolerance")

    return LoadedProject(
        manifest=manifest,
        original_bytes=orig_bytes,
        corrected_bytes=corr_bytes,
        mask_array=mask_arr,
        zones=zones,
        tolerance=tolerance,
        region_states=region_states,
    )
