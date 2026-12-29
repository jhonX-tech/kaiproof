"""Exportación de informe HTML autónomo y PNG del mapa de diferencias."""

from __future__ import annotations

import base64
import html
import io
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional, Sequence

import numpy as np

from core.diff_render import render_annotated_diff_png
from core.models import (
    APP_VERSION,
    REPORT_DISCLAIMER,
    DiffResult,
    MetadataComparison,
    PixelCategory,
    PngMetadata,
    ZoneRect,
)

_CATEGORY_LABELS = {
    PixelCategory.IN_ZONE_GT_T: "Dentro de zona (> T) [Verde]",
    PixelCategory.OUT_ZONE_GT_T: "Fuera de zona (> T) [Rojo]",
    PixelCategory.OUT_ZONE_LE_T: "Fuera de zona (1..T) [Amarillo rayas]",
    PixelCategory.IN_ZONE_LE_T: "Dentro de zona (1..T) [Amarillo puntos]",
}


def export_report(
    html_path: str | Path,
    orig_meta: PngMetadata,
    corr_meta: PngMetadata,
    meta_cmp: MetadataComparison,
    zones: Sequence[ZoneRect],
    diff_result: DiffResult,
    base_rgba: Optional[np.ndarray] = None,
    protected_paths: Sequence[str | Path] = (),
) -> tuple[Path, Path]:
    """Genera el PNG del mapa de diferencias y el informe HTML autónomo."""
    out_html = Path(html_path)
    out_png = out_html.with_name(f"{out_html.stem}_mapa.png")

    protected_resolved = {Path(p).resolve() for p in protected_paths if p is not None}
    if out_html.resolve() in protected_resolved or out_png.resolve() in protected_resolved:
        raise ValueError("Bloqueado: no se permite exportar sobre la ruta de una imagen original.")

    out_html.parent.mkdir(parents=True, exist_ok=True)

    map_img = render_annotated_diff_png(
        diff_result.category_map,
        zones=zones,
        base_rgba=base_rgba,
    )
    map_img.save(out_png, format="PNG")

    buf = io.BytesIO()
    map_img.save(buf, format="PNG")
    b64_png = base64.b64encode(buf.getvalue()).decode("ascii")

    warnings_html = "".join(f"<li>{html.escape(w)}</li>" for w in diff_result.warnings) or "<li>Ninguno</li>"

    zones_rows = ""
    empty_set = set(diff_result.zones_without_changes)
    for idx, z in enumerate(zones):
        sin_cambios = "Sí (sin cambios)" if idx in empty_set else "No"
        zones_rows += (
            f"<tr><td>Z{idx + 1}</td>"
            f"<td>[{z.x0}, {z.x1}) × [{z.y0}, {z.y1})</td>"
            f"<td>{html.escape(z.label or '—')}</td>"
            f"<td>{sin_cambios}</td></tr>"
        )
    if not zones_rows:
        zones_rows = "<tr><td colspan='4'>Sin zonas autorizadas definidas</td></tr>"

    cat_rows = ""
    for cat in (
        PixelCategory.OUT_ZONE_GT_T,
        PixelCategory.OUT_ZONE_LE_T,
        PixelCategory.IN_ZONE_GT_T,
        PixelCategory.IN_ZONE_LE_T,
    ):
        cat_rows += (
            f"<tr><td>{html.escape(_CATEGORY_LABELS[cat])}</td>"
            f"<td>{diff_result.category_counts.get(cat, 0):,}</td></tr>"
        )

    meta_rows = ""
    for campo, vo, vc in meta_cmp.differences:
        meta_rows += (
            f"<tr><td>{html.escape(campo)}</td>"
            f"<td>{html.escape(vo)}</td>"
            f"<td>{html.escape(vc)}</td></tr>"
        )
    if not meta_rows:
        meta_rows = "<tr><td colspan='3'>Sin discrepancias de metadatos</td></tr>"

    region_rows = ""
    for r in diff_result.regions[:500]:
        region_rows += (
            f"<tr><td>#{r.region_id}</td>"
            f"<td>{html.escape(_CATEGORY_LABELS.get(r.category, str(r.category)))}</td>"
            f"<td>[{r.x0}, {r.x1}) × [{r.y0}, {r.y1})</td>"
            f"<td>{r.pixel_count:,}{' (bloque)' if r.is_merged_block else ''}</td>"
            f"<td>{html.escape(r.review_state.value)}</td></tr>"
        )
    if not region_rows:
        region_rows = "<tr><td colspan='5'>Sin regiones con diferencias</td></tr>"

    now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")

    doc = f"""<!DOCTYPE html>
<html lang="es">
<head>
<meta charset="utf-8">
<title>KaiProof v{APP_VERSION} — Informe de auditoría visual</title>
<style>
  body {{ font-family: system-ui, -apple-system, Segoe UI, sans-serif; margin: 24px; color: #0f172a; background: #f8fafc; }}
  h1, h2 {{ color: #1e293b; }}
  .disclaimer {{ background: #fef3c7; border-left: 4px solid #d97706; padding: 12px 16px; font-weight: 600; margin-bottom: 20px; }}
  .status-box {{ background: #e2e8f0; padding: 12px 16px; border-radius: 6px; margin-bottom: 16px; font-size: 1.1em; }}
  table {{ border-collapse: collapse; width: 100%; margin-bottom: 20px; background: #fff; }}
  th, td {{ border: 1px solid #cbd5e1; padding: 8px 10px; text-align: left; font-size: 0.92em; }}
  th {{ background: #f1f5f9; }}
  code {{ font-family: Consolas, monospace; font-size: 0.88em; word-break: break-all; }}
  img.map {{ max-width: 100%; border: 1px solid #94a3b8; background: #18181c; }}
</style>
</head>
<body>
  <h1>KaiProof v{APP_VERSION} — Informe de auditoría visual</h1>
  <p>Generado: {html.escape(now_str)}</p>

  <div class="disclaimer">{html.escape(REPORT_DISCLAIMER)}</div>

  <div class="status-box">
    <strong>Estado:</strong> {html.escape(diff_result.status.value)}<br>
    <strong>Dimensiones:</strong> {diff_result.width} × {diff_result.height} px ({diff_result.total_pixels:,} píxeles)<br>
    <strong>Tolerancia (T):</strong> {diff_result.tolerance} | <strong>% autorizado:</strong> {diff_result.authorized_pct:.2f} %
  </div>

  <h2>Huellas y ajustes de entrada</h2>
  <table>
    <tr><th>Archivo</th><th>SHA-256</th><th>Conversiones a RGBA</th></tr>
    <tr>
      <td>Original</td>
      <td><code>{html.escape(orig_meta.sha256)}</code></td>
      <td>{html.escape(', '.join(orig_meta.conversions) or 'Ninguna')}</td>
    </tr>
    <tr>
      <td>Corregida</td>
      <td><code>{html.escape(corr_meta.sha256)}</code></td>
      <td>{html.escape(', '.join(corr_meta.conversions) or 'Ninguna')}</td>
    </tr>
  </table>

  <h2>Conteos de diferencias</h2>
  <table>
    <tr><th>Métrica / Categoría</th><th>Píxeles</th></tr>
    <tr><td><strong>Conteo exacto total (independiente de T)</strong></td><td><strong>{diff_result.exact_diff_count:,}</strong></td></tr>
    <tr><td>RGB distinto con alfa 0 en ambas (informado aparte)</td><td>{diff_result.invisible_rgb_diff_count:,}</td></tr>
    {cat_rows}
  </table>

  <h2>Avisos</h2>
  <ul>{warnings_html}</ul>

  <h2>Metadatos de color y orientación</h2>
  <table>
    <tr><th>Campo</th><th>Original</th><th>Corregida</th></tr>
    {meta_rows}
  </table>

  <h2>Zonas autorizadas</h2>
  <table>
    <tr><th>ID</th><th>Coordenadas [x0, x1) × [y0, y1)</th><th>Etiqueta</th><th>Sin cambios</th></tr>
    {zones_rows}
  </table>

  <h2>Mapa de diferencias</h2>
  <p>Archivo PNG exportado: <code>{html.escape(out_png.name)}</code></p>
  <img class="map" src="data:image/png;base64,{b64_png}" alt="Mapa de diferencias KaiProof">

  <h2>Regiones de diferencias ({len(diff_result.regions)})</h2>
  {f"<p>Se muestran 500 de {len(diff_result.regions)} regiones.</p>" if len(diff_result.regions) > 500 else ""}
  <table>
    <tr><th>Región</th><th>Categoría</th><th>Caja</th><th>Píxeles</th><th>Revisión</th></tr>
    {region_rows}
  </table>
  <footer style="margin-top:24px;padding-top:12px;border-top:1px solid #cbd5e1;color:#64748b;font-size:0.85em;text-align:center;">
    Generado con <strong>KaiProof v{APP_VERSION}</strong> · Desarrollado por <strong>jhonX-tech</strong> · Licencia Apache-2.0
  </footer>
</body>
</html>
"""
    out_html.write_text(doc, encoding="utf-8")
    return out_html, out_png
