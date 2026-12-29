"""Carga y exportación atómica en PNG, JPG, PDF, PSD y AI (compatible PDF)."""

from __future__ import annotations

import io
import math
import os
import struct
import tempfile
from pathlib import Path
from typing import Optional, Sequence

import numpy as np
from PIL import Image, ImageOps

from core.models import APP_VERSION, MAX_MEGAPIXELS, PngMetadata
from core.png_inspect import (
    PngValidationError,
    check_available_memory,
    compute_sha256,
    inject_png_metadata_chunks,
    inspect_png,
    load_png_rgba,
)

SUPPORTED_OPEN_EXTENSIONS = (".png", ".jpg", ".jpeg", ".pdf", ".psd", ".ai")
SUPPORTED_SAVE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".pdf", ".psd", ".ai")

OPEN_FILE_FILTER = (
    "Todos los formatos soportados (*.png *.jpg *.jpeg *.pdf *.psd *.ai);;"
    "PNG (*.png);;JPEG (*.jpg *.jpeg);;PDF (*.pdf);;Photoshop PSD (*.psd);;Illustrator AI (*.ai)"
)

SAVE_FILE_FILTER = (
    "PNG (*.png);;JPEG (*.jpg *.jpeg);;PDF (*.pdf);;Photoshop PSD (*.psd);;Illustrator AI (*.ai)"
)


class FormatIOError(ValueError):
    """Error al leer o exportar un archivo gráfico o de documento."""


def _ensure_not_protected(target: Path, protected_paths: Sequence[str | Path]) -> None:
    resolved = target.resolve()
    protected = {Path(p).resolve() for p in protected_paths if p is not None}
    if resolved in protected:
        raise FormatIOError(
            "Bloqueado: no se permite sobrescribir ninguno de los archivos originales."
        )


def _atomic_write_bytes(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".kaiproof_out_", dir=str(target.parent))
    os.close(fd)
    tmp_path = Path(tmp_name)
    try:
        tmp_path.write_bytes(data)
        os.replace(tmp_path, target)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise


def write_psd_rgba_bytes(rgba: np.ndarray) -> bytes:
    """Codifica un arreglo RGBA uint8 (H, W, 4) como archivo Adobe Photoshop PSD v1 (8BPS) válido."""
    if rgba.ndim != 3 or rgba.shape[2] != 4 or rgba.dtype != np.uint8:
        raise FormatIOError("Se requiere una imagen RGBA uint8 para exportar a PSD.")
    h, w = rgba.shape[:2]
    # Header: 8BPS, version=1, 6 reserved bytes, channels=4, height, width, depth=8, mode=3 (RGB)
    header = struct.pack(">4sH6sHIIHH", b"8BPS", 1, b"\x00" * 6, 4, h, w, 8, 3)
    color_mode_data = struct.pack(">I", 0)
    image_resources = struct.pack(">I", 0)
    layer_and_mask = struct.pack(">I", 0)
    # Image Data section: compression=0 (raw), followed by planar R, G, B, A uint8 bytes
    compression = struct.pack(">H", 0)
    r_ch = np.ascontiguousarray(rgba[:, :, 0]).tobytes()
    g_ch = np.ascontiguousarray(rgba[:, :, 1]).tobytes()
    b_ch = np.ascontiguousarray(rgba[:, :, 2]).tobytes()
    a_ch = np.ascontiguousarray(rgba[:, :, 3]).tobytes()
    return header + color_mode_data + image_resources + layer_and_mask + compression + r_ch + g_ch + b_ch + a_ch


def _render_pdf_like(path: Path, dpi: int, is_ai: bool, check_ram: bool = True) -> tuple[np.ndarray, PngMetadata]:
    import pymupdf

    raw = path.read_bytes()
    if is_ai and not raw.startswith(b"%PDF-"):
        raise FormatIOError(
            "Este archivo .ai no contiene compatibilidad PDF (formato PostScript antiguo no soportado). "
            "Guárdalo en Illustrator con 'Crear archivo compatible con PDF'."
        )

    try:
        doc = pymupdf.open(stream=raw, filetype="pdf")
    except Exception as exc:
        raise FormatIOError(f"No se pudo abrir el documento {'AI' if is_ai else 'PDF'}: {exc}") from exc

    try:
        if doc.needs_pass:
            raise FormatIOError("El documento está protegido con contraseña.")
        if len(doc) == 0:
            raise FormatIOError("El documento no contiene páginas.")
        page = doc[0]
        rect = page.rect
        zoom = max(0.5, dpi / 72.0)
        est_w = max(1, math.ceil(rect.width * zoom))
        est_h = max(1, math.ceil(rect.height * zoom))
        if est_w * est_h > MAX_MEGAPIXELS:
            scale_down = (MAX_MEGAPIXELS / float(est_w * est_h)) ** 0.5
            zoom *= scale_down
            dpi = max(1, int(round(zoom * 72.0)))
            est_w = max(1, math.ceil(rect.width * zoom))
            est_h = max(1, math.ceil(rect.height * zoom))

        if check_ram:
            check_available_memory(est_w * est_h)

        mat = pymupdf.Matrix(zoom, zoom)
        pix = page.get_pixmap(matrix=mat, alpha=False, colorspace=pymupdf.csRGB)
        arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape((pix.height, pix.width, pix.n)).copy()
        if pix.n == 3:
            alpha = np.full((pix.height, pix.width, 1), 255, dtype=np.uint8)
            arr = np.concatenate([arr, alpha], axis=2)

        kind = "AI (compatible PDF)" if is_ai else "PDF"
        note = f"{kind} pág. 1 rasterizada a RGBA ({dpi} DPI)"
        if len(doc) > 1:
            note += f" [de {len(doc)} págs.]"

        meta = PngMetadata(
            width=arr.shape[1],
            height=arr.shape[0],
            bit_depth=8,
            color_type=6,
            interlace=0,
            sha256=compute_sha256(path),
            file_size=path.stat().st_size,
            conversions=[note],
        )
        return arr, meta
    finally:
        doc.close()


def load_image_any_format(
    path: str | Path,
    dpi: int = 150,
    check_ram: bool = True,
) -> tuple[np.ndarray, PngMetadata]:
    """Carga PNG, JPG, PDF, PSD o AI (compatible PDF) a RGBA uint8 sin modificar el original."""
    p = Path(path)
    if not p.is_file():
        raise FormatIOError(f"El archivo no existe: {p}")

    ext = p.suffix.lower()
    if ext == ".png":
        return load_png_rgba(p, check_ram=check_ram)

    if ext in (".jpg", ".jpeg"):
        raw = p.read_bytes()
        if not raw.startswith(b"\xff\xd8\xff"):
            raise FormatIOError("El archivo no es un JPEG válido (firma ausente).")
        try:
            with Image.open(io.BytesIO(raw)) as img:
                img.load()
                w, h = img.size
                if w * h > MAX_MEGAPIXELS:
                    raise PngValidationError(f"La imagen excede 80 MP ({w * h:,} px).")
                if check_ram:
                    check_available_memory(w * h)
                exif = img.getexif()
                orientation = int(exif.get(274, 1)) if exif else 1
                raw_icc = img.info.get("icc_profile")
                iccp_profile = bytes(raw_icc) if isinstance(raw_icc, (bytes, bytearray)) and raw_icc else None
                conversions = ["JPEG convertido a RGBA (formato con pérdida)"]
                if orientation != 1:
                    img = ImageOps.exif_transpose(img)
                    conversions.append(f"Orientación EXIF ({orientation}) aplicada")
                arr = np.asarray(img.convert("RGBA"), dtype=np.uint8).copy()
        except (PngValidationError, MemoryError):
            raise
        except Exception as exc:
            raise FormatIOError(f"Archivo JPEG corrupto o ilegible: {exc}") from exc
        meta = PngMetadata(
            width=arr.shape[1],
            height=arr.shape[0],
            bit_depth=8,
            color_type=6,
            interlace=0,
            sha256=compute_sha256(p),
            file_size=p.stat().st_size,
            conversions=conversions,
            iccp_name="embedded_icc" if iccp_profile is not None else None,
            iccp_profile=iccp_profile,
            exif_orientation=1,
        )
        return arr, meta

    if ext == ".pdf":
        return _render_pdf_like(p, dpi=dpi, is_ai=False, check_ram=check_ram)

    if ext == ".ai":
        return _render_pdf_like(p, dpi=dpi, is_ai=True, check_ram=check_ram)

    if ext == ".psd":
        from psd_tools import PSDImage

        try:
            psd = PSDImage.open(str(p))
        except Exception as exc:
            raise FormatIOError(f"No se pudo abrir el archivo PSD: {exc}") from exc
        if psd.width * psd.height > MAX_MEGAPIXELS:
            raise PngValidationError(f"El PSD excede 80 MP ({psd.width * psd.height:,} px).")
        if check_ram:
            check_available_memory(psd.width * psd.height)
        try:
            comp = psd.composite()
        except Exception as exc:
            raise FormatIOError(f"PSD corrupto o no soportado: {exc}") from exc
        if comp is None:
            raise FormatIOError("El archivo PSD no contiene una imagen compuesta válida.")
        raw_icc = comp.info.get("icc_profile")
        if not raw_icc:
            try:
                res = psd.image_resources.get_data(1039)  # Resource.ICC_PROFILE
                if isinstance(res, (bytes, bytearray)) and res:
                    raw_icc = bytes(res)
            except Exception:
                raw_icc = None
        iccp_profile = bytes(raw_icc) if isinstance(raw_icc, (bytes, bytearray)) and raw_icc else None
        arr = np.asarray(comp.convert("RGBA"), dtype=np.uint8).copy()
        meta = PngMetadata(
            width=arr.shape[1],
            height=arr.shape[0],
            bit_depth=8,
            color_type=6,
            interlace=0,
            sha256=compute_sha256(p),
            file_size=p.stat().st_size,
            conversions=[f"PSD compuesto ({len(list(psd))} capas) rasterizado a RGBA"],
            iccp_name="embedded_icc" if iccp_profile is not None else None,
            iccp_profile=iccp_profile,
        )
        return arr, meta

    raise FormatIOError(
        f"Formato no soportado: '{ext}'. Formatos válidos: {', '.join(SUPPORTED_OPEN_EXTENSIONS)}."
    )


def save_image_any_format(
    rgba: np.ndarray,
    target_path: str | Path,
    protected_paths: Sequence[str | Path] = (),
    jpg_quality: int = 92,
) -> Path:
    """Exporta una imagen RGBA uint8 de forma atómica a PNG, JPG, PDF, PSD o AI (compatible PDF)."""
    target = Path(target_path)
    _ensure_not_protected(target, protected_paths)

    ext = target.suffix.lower()
    if ext not in SUPPORTED_SAVE_EXTENSIONS:
        raise FormatIOError(
            f"Formato de exportación no soportado: '{ext}'. Usa: {', '.join(SUPPORTED_SAVE_EXTENSIONS)}."
        )

    if ext == ".png":
        buf = io.BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(buf, format="PNG")
        _atomic_write_bytes(target, buf.getvalue())
        return target

    if ext in (".jpg", ".jpeg"):
        # Componer sobre blanco para formatos sin canal alfa
        im_rgba = Image.fromarray(rgba, mode="RGBA")
        bg = Image.new("RGB", im_rgba.size, (255, 255, 255))
        bg.paste(im_rgba, mask=im_rgba.split()[3])
        buf = io.BytesIO()
        bg.save(buf, format="JPEG", quality=max(10, min(100, jpg_quality)), subsampling=0)
        _atomic_write_bytes(target, buf.getvalue())
        return target

    if ext in (".pdf", ".ai"):
        import pymupdf

        h, w = rgba.shape[:2]
        # Usar 150 DPI para tamaño físico razonable en página PDF/AI
        dpi = 150.0
        pt_w = (w / dpi) * 72.0
        pt_h = (h / dpi) * 72.0

        png_buf = io.BytesIO()
        Image.fromarray(rgba, mode="RGBA").save(png_buf, format="PNG")
        png_bytes = png_buf.getvalue()

        doc = pymupdf.open()
        try:
            page = doc.new_page(width=pt_w, height=pt_h)
            page.insert_image(pymupdf.Rect(0, 0, pt_w, pt_h), stream=png_bytes)
            doc.set_metadata(
                {
                    "title": target.stem,
                    "creator": f"KaiProof v{APP_VERSION} — jhonX-tech",
                    "subject": "Exportación compuesta rasterizada"
                    + (" (AI compatible con PDF)" if ext == ".ai" else ""),
                }
            )
            pdf_bytes = doc.tobytes(deflate=True)
        finally:
            doc.close()

        _atomic_write_bytes(target, pdf_bytes)
        return target

    if ext == ".psd":
        psd_bytes = write_psd_rgba_bytes(rgba)
        _atomic_write_bytes(target, psd_bytes)
        return target

    raise FormatIOError(f"Formato no manejado: '{ext}'")


def save_png_preserving_metadata(
    rgba: np.ndarray,
    target_path: str | Path,
    source_path: Optional[Path] = None,
    source_meta: Optional[PngMetadata] = None,
) -> Path:
    """Guarda un PNG RGBA conservando los metadatos de color/orientación del archivo origen."""
    target = Path(target_path)
    buf = io.BytesIO()
    save_kwargs: dict = {"format": "PNG"}
    if source_meta is not None and source_meta.iccp_profile:
        save_kwargs["icc_profile"] = source_meta.iccp_profile
    Image.fromarray(rgba, mode="RGBA").save(buf, **save_kwargs)
    png_bytes = buf.getvalue()
    if source_path is not None and source_path.suffix.lower() == ".png" and source_path.is_file():
        png_bytes = inject_png_metadata_chunks(png_bytes, source_path)
    _atomic_write_bytes(target, png_bytes)
    return target
