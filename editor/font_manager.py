"""Gestión, caché, coincidencia calibrada e instalación de fuentes locales y desde internet."""

from __future__ import annotations

import ctypes
import io
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

import numpy as np
import requests
from PIL import ImageFont

from editor.font_matcher import FontMatch, rank_fonts_by_glyph_match

LOCAL_FONTS_DIR = Path("fonts")
_GOOGLE_METADATA_URL = "https://fonts.google.com/metadata/fonts"
_GOOGLE_CSS2_URL = "https://fonts.googleapis.com/css2"

_FONTS_CACHE: Optional[list[FontEntry]] = None
_FONTS_CACHE_SIG: Optional[tuple] = None
_GOOGLE_CATALOG_CACHE: Optional[list[dict]] = None


@dataclass(frozen=True)
class FontEntry:
    """Fuente disponible en el sistema o descargada."""

    family: str
    style: str
    path: Path
    source: str  # "sistema" | "descargada"

    @property
    def display_name(self) -> str:
        return f"{self.family} ({self.style}) [{self.source}]"


def _windows_user_fonts_dir() -> Path:
    local_app = os.environ.get("LOCALAPPDATA", "")
    if local_app:
        return Path(local_app) / "Microsoft" / "Windows" / "Fonts"
    return LOCAL_FONTS_DIR


def invalidate_fonts_cache() -> None:
    global _FONTS_CACHE, _FONTS_CACHE_SIG
    _FONTS_CACHE = None
    _FONTS_CACHE_SIG = None


def list_installed_fonts(force_refresh: bool = False) -> list[FontEntry]:
    """Lista fuentes TTF/OTF instaladas en Windows y en la carpeta local fonts/ (con caché)."""
    global _FONTS_CACHE, _FONTS_CACHE_SIG

    dirs: list[tuple[Path, str]] = [
        (Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts", "sistema"),
        (_windows_user_fonts_dir(), "sistema"),
        (LOCAL_FONTS_DIR, "descargada"),
    ]

    sig_parts = []
    for d, _ in dirs:
        if d.is_dir():
            st = d.stat()
            sig_parts.append((str(d), st.st_mtime_ns))
        else:
            sig_parts.append((str(d), 0))
    sig = tuple(sig_parts)

    if not force_refresh and _FONTS_CACHE is not None and _FONTS_CACHE_SIG == sig:
        return list(_FONTS_CACHE)

    seen_paths: set[Path] = set()
    entries: list[FontEntry] = []

    for d, src in dirs:
        if not d.is_dir():
            continue
        for fpath in d.iterdir():
            if fpath.suffix.lower() not in {".ttf", ".otf"}:
                continue
            resolved = fpath.resolve()
            if resolved in seen_paths:
                continue
            seen_paths.add(resolved)
            try:
                font = ImageFont.truetype(str(fpath), size=20)
                family, style = font.getname()
                entries.append(
                    FontEntry(
                        family=family or fpath.stem,
                        style=style or "Regular",
                        path=fpath,
                        source=src,
                    )
                )
            except Exception:
                continue

    entries.sort(key=lambda e: (e.source != "descargada", e.family.lower(), e.style.lower()))
    _FONTS_CACHE = entries
    _FONTS_CACHE_SIG = sig
    return list(entries)


def suggest_matching_fonts(
    rgba: np.ndarray,
    box: tuple[int, int, int, int],
    fonts: list[FontEntry],
    bg_rgba: tuple[int, int, int, int],
    limit: int = 12,
    text: str = "",
) -> list[FontEntry]:
    """Ordena las fuentes instaladas usando coincidencia de glifos calibrada si hay texto."""
    matches = suggest_font_matches(rgba, box, fonts, bg_rgba, text=text, limit=limit)
    if matches:
        by_path = {f.path: f for f in fonts}
        return [by_path[m.font_path] for m in matches if m.font_path in by_path]

    # Respaldo rápido por densidad de trazo cuando no hay texto OCR disponible
    x0, y0, x1, y1 = box
    patch = rgba[max(0, y0) : y1, max(0, x0) : x1, :3].astype(np.int16)
    if patch.size == 0:
        return fonts[:limit]
    dist = np.abs(patch - np.array(bg_rgba[:3], dtype=np.int16)).sum(axis=2)
    fg_ratio = float(np.count_nonzero(dist > 60)) / max(1, dist.size)
    prefer_bold = fg_ratio >= 0.22
    scored: list[tuple[int, FontEntry]] = []
    for f in fonts:
        score = 0
        st = f.style.lower()
        fam = f.family.lower()
        is_bold = any(k in st for k in ("bold", "black", "heavy", "extrabold", "semibold"))
        if prefer_bold and is_bold:
            score += 3
        elif not prefer_bold and not is_bold:
            score += 2
        if f.source == "descargada":
            score += 2
        if any(k in fam for k in ("arial", "segoe", "montserrat", "poppins", "inter", "roboto", "impact")):
            score += 1
        scored.append((score, f))
    scored.sort(key=lambda item: (-item[0], item[1].family.lower()))
    return [f for _, f in scored[:limit]]


def suggest_font_matches(
    rgba: np.ndarray,
    box: tuple[int, int, int, int],
    fonts: list[FontEntry],
    bg_rgba: tuple[int, int, int, int],
    text: str = "",
    limit: int = 12,
) -> list[FontMatch]:
    """Devuelve resultados detallados con % de coincidencia usando el motor calibrado de glifos."""
    if not text.strip():
        return []
    return rank_fonts_by_glyph_match(
        rgba=rgba,
        box=box,
        text=text,
        fonts=fonts,
        bg_rgba=bg_rgba,
        limit=limit,
    )


def pick_default_font_index(fonts: list[FontEntry]) -> int:
    """Selecciona una fuente inicial limpia (Segoe UI / Arial / Roboto) en lugar de la primera alfabética."""
    preferred = ("segoe ui", "arial", "roboto", "inter", "open sans", "calibri")
    for name in preferred:
        for idx, f in enumerate(fonts):
            if f.family.lower() == name and "regular" in f.style.lower():
                return idx
    for name in preferred:
        for idx, f in enumerate(fonts):
            if name in f.family.lower():
                return idx
    return 0


def search_google_fonts(
    query: str = "",
    category: Optional[str] = None,
    limit: int = 25,
) -> list[dict]:
    """Consulta el catálogo de Google Fonts ordenado por POPULARIDAD (no alfabético)."""
    global _GOOGLE_CATALOG_CACHE
    if _GOOGLE_CATALOG_CACHE is None:
        resp = requests.get(_GOOGLE_METADATA_URL, timeout=10)
        resp.raise_for_status()
        raw = resp.text
        if raw.startswith(")]}'"):
            raw = raw.split("\n", 1)[1]
        data = json.loads(raw)
        items = data.get("familyMetadataList", [])
        # Ordenar por popularidad real (menor número = más popular)
        items.sort(key=lambda x: (int(x.get("popularity", 99999)), str(x.get("family", "")).lower()))
        _GOOGLE_CATALOG_CACHE = items

    q = query.strip().lower()
    cat_filter = category.strip().lower() if category else None
    # Permitir escribir categorías directamente como "serif", "sans", "display", "mono"
    if not cat_filter and q in ("serif", "sans", "sans serif", "display", "mono", "monospace", "handwriting"):
        cat_filter = "sans serif" if q == "sans" else ("monospace" if q == "mono" else q)
        q = ""

    matches: list[dict] = []
    for item in _GOOGLE_CATALOG_CACHE:
        fam = str(item.get("family", ""))
        item_cat = str(item.get("category", ""))
        if cat_filter and item_cat.lower() != cat_filter:
            continue
        if q and q not in fam.lower() and q not in item_cat.lower():
            continue
        fonts_map = item.get("fonts", {})
        weights = sorted(fonts_map.keys(), key=lambda w: int(re.sub(r"[^0-9]", "", w) or "400"))
        matches.append(
            {
                "family": fam,
                "category": item_cat,
                "weights": weights,
                "popularity": int(item.get("popularity", 99999)),
            }
        )
        if len(matches) >= limit:
            break
    return matches


def _register_windows_user_font(ttf_path: Path, font_title: str) -> None:
    """Registra la fuente para el usuario actual en Windows sin requerir permisos de administrador."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows NT\CurrentVersion\Fonts",
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            winreg.SetValueEx(key, f"{font_title} (TrueType)", 0, winreg.REG_SZ, str(ttf_path))
    except Exception:
        pass

    try:
        ctypes.windll.gdi32.AddFontResourceW(str(ttf_path))
        # Notificar a ventanas activas del cambio de fuentes sin bloquear
        HWND_BROADCAST = 0xFFFF
        WM_FONTCHANGE = 0x001D
        SMTO_ABORTIFHUNG = 0x0002
        ctypes.windll.user32.SendMessageTimeoutW(
            HWND_BROADCAST, WM_FONTCHANGE, 0, 0, SMTO_ABORTIFHUNG, 500, None
        )
    except Exception:
        pass


def install_google_font(family: str, weight: str = "700") -> FontEntry:
    """Descarga una fuente TTF/OTF de Google Fonts, la valida e instala para el usuario."""
    clean_weight = re.sub(r"[^0-9]", "", weight) or "400"
    headers = {"User-Agent": "Mozilla/4.0 (compatible; KaiProof/0.2)"}
    css_resp = requests.get(
        _GOOGLE_CSS2_URL,
        params={"family": f"{family}:wght@{clean_weight}"},
        headers=headers,
        timeout=15,
    )
    if css_resp.status_code != 200:
        css_resp = requests.get(
            _GOOGLE_CSS2_URL,
            params={"family": family},
            headers=headers,
            timeout=15,
        )
    css_resp.raise_for_status()

    urls = re.findall(r"url\((https://[^)]+\.(?:ttf|otf))\)", css_resp.text)
    if not urls:
        raise ValueError(f"No se encontró archivo TTF/OTF descargable para '{family}'.")

    font_resp = requests.get(urls[0], timeout=20)
    font_resp.raise_for_status()
    font_bytes = font_resp.content

    pil_font = ImageFont.truetype(io.BytesIO(font_bytes), size=20)
    fam_name, style_name = pil_font.getname()

    safe_name = re.sub(r"[^A-Za-z0-9_-]+", "_", f"{family}_{clean_weight}")
    ext = ".otf" if urls[0].lower().endswith(".otf") else ".ttf"

    user_dir = _windows_user_fonts_dir()
    user_dir.mkdir(parents=True, exist_ok=True)
    target_path = user_dir / f"{safe_name}{ext}"
    target_path.write_bytes(font_bytes)

    LOCAL_FONTS_DIR.mkdir(parents=True, exist_ok=True)
    (LOCAL_FONTS_DIR / f"{safe_name}{ext}").write_bytes(font_bytes)

    _register_windows_user_font(target_path, f"{fam_name or family} {style_name or clean_weight}")
    invalidate_fonts_cache()

    return FontEntry(
        family=fam_name or family,
        style=style_name or clean_weight,
        path=target_path,
        source="descargada",
    )
