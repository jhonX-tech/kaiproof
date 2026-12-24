"""Pruebas del módulo editor v0.2 (OCR local, gestión de fuentes y parcheo no destructivo)."""

from __future__ import annotations

import io
import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from core.diff_engine import compare_images
from core.models import AuditStatus, ZoneRect
from editor.font_manager import (
    FontEntry,
    install_google_font,
    list_installed_fonts,
    search_google_fonts,
    suggest_matching_fonts,
)
from editor.patcher import replace_text_in_rgba
from editor.text_detect import detect_text_regions, sample_region_colors


def test_list_and_suggest_installed_fonts() -> None:
    fonts = list_installed_fonts()
    assert len(fonts) > 0
    arr = np.full((60, 120, 4), 20, dtype=np.uint8)
    arr[15:45, 20:100] = (255, 255, 255, 255)
    suggested = suggest_matching_fonts(arr, (10, 10, 110, 50), fonts, bg_rgba=(20, 20, 20, 255), limit=5)
    assert len(suggested) > 0


def test_ocr_detect_and_non_destructive_patch_stays_inside_zone() -> None:
    fonts = list_installed_fonts()
    font_path = fonts[0].path
    img = Image.new("RGBA", (320, 120), (15, 23, 42, 255))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(font_path), size=48)
    d.text((80, 30), "$15", fill=(249, 115, 22, 255), font=font)
    orig = np.asarray(img, dtype=np.uint8)
    orig_copy = orig.copy()

    regions = detect_text_regions(orig, min_confidence=0.2)
    assert any("15" in r.text for r in regions)
    r = next(r for r in regions if "15" in r.text)

    # Expandir 4 px la zona autorizada para cubrir antialiasing del borde
    zx0, zy0 = max(0, r.x0 - 4), max(0, r.y0 - 4)
    zx1, zy1 = min(320, r.x1 + 4), min(120, r.y1 + 4)

    edited = replace_text_in_rgba(
        orig,
        x0=zx0,
        y0=zy0,
        x1=zx1,
        y1=zy1,
        new_text="$20",
        font_path=font_path,
        font_size=r.estimated_font_size,
        fg_rgba=r.fg_rgba,
        bg_rgba=r.bg_rgba,
        use_inpaint=True,
    )

    # El arreglo original nunca se muta
    assert np.array_equal(orig, orig_copy)

    # Auditar con KaiProof: el cambio debe quedar 100% dentro de la zona
    audit = compare_images(orig, edited, zones=[ZoneRect(zx0, zy0, zx1, zy1)])
    assert audit.status == AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA
    assert audit.exact_diff_count > 0


def test_search_and_install_google_font_mocked(tmp_path: Path) -> None:
    # Usar una fuente TTF real del sistema como payload simulado de descarga
    real_ttf = next(f.path for f in list_installed_fonts() if f.path.suffix.lower() == ".ttf")
    ttf_bytes = real_ttf.read_bytes()

    meta_payload = ")]}'\n" + json.dumps(
        {
            "familyMetadataList": [
                {"family": "ABeeZee", "category": "Sans Serif", "popularity": 114, "fonts": {"400": {}}},
                {"family": "Montserrat", "category": "Sans Serif", "popularity": 8, "fonts": {"700": {}}},
                {"family": "Playfair Display", "category": "Serif", "popularity": 13, "fonts": {"700": {}}},
                {"family": "Roboto", "category": "Sans Serif", "popularity": 2, "fonts": {"400": {}}},
            ]
        }
    )

    def fake_get(url, **_kwargs):
        resp = MagicMock()
        resp.status_code = 200
        if "metadata/fonts" in url:
            resp.text = meta_payload
        elif "fonts.googleapis.com/css2" in url:
            resp.text = "@font-face { src: url(https://fonts.gstatic.com/s/montserrat/v1/test.ttf) format('truetype'); }"
        else:
            resp.content = ttf_bytes
        return resp

    import editor.font_manager as fm

    fm._GOOGLE_CATALOG_CACHE = None
    try:
        with patch("editor.font_manager.requests.get", side_effect=fake_get), patch(
            "editor.font_manager._windows_user_fonts_dir", return_value=tmp_path / "win_fonts"
        ), patch("editor.font_manager.LOCAL_FONTS_DIR", tmp_path / "local_fonts"), patch(
            "editor.font_manager._register_windows_user_font"
        ):
            # Vacío ordena por popularidad (Roboto primero, NO ABeeZee)
            pop = search_google_fonts("")
            assert pop[0]["family"] == "Roboto"

            # Filtro por categoría Serif
            serifs = search_google_fonts("", category="Serif")
            assert len(serifs) == 1 and serifs[0]["family"] == "Playfair Display"

            found = search_google_fonts("mont")
            assert len(found) == 1 and found[0]["family"] == "Montserrat"

            installed = install_google_font("Montserrat", weight="700")
            assert installed.path.is_file()
            assert installed.source == "descargada"
    finally:
        fm._GOOGLE_CATALOG_CACHE = None


def test_long_title_not_truncated_and_serif_classification() -> None:
    from editor.font_manager import pick_default_font_index
    from editor.font_matcher import classify_glyph_style, rank_fonts_by_glyph_match
    from editor.text_detect import extract_glyph_mask

    fonts = list_installed_fonts()
    # Default nunca debe ser ABeeZee alfabética si existen fuentes estándar
    def_idx = pick_default_font_index(fonts)
    assert fonts[def_idx].family.lower() != "abeezee"

    times_b = next(
        f for f in fonts if "times new roman" in f.family.lower() and "bold" in f.style.lower()
    )
    txt = "El primer aroma de Izalco"
    img = Image.new("RGBA", (720, 120), (251, 245, 233, 255))
    d = ImageDraw.Draw(img)
    d.text((20, 26), txt, fill=(24, 52, 38, 255), font=ImageFont.truetype(str(times_b.path), size=44))
    arr = np.asarray(img, dtype=np.uint8)

    gm = extract_glyph_mask(arr, 10, 15, 700, 105, (251, 245, 233, 255))
    prof = classify_glyph_style(gm)
    assert prof.category == "Serif"

    matches = rank_fonts_by_glyph_match(
        arr, (10, 15, 700, 105), txt, fonts, bg_rgba=(251, 245, 233, 255), limit=5
    )
    assert matches[0].font_path == times_b.path
    assert matches[0].match_pct >= 80


def test_calibration_file_contains_cross_validation_metrics() -> None:
    import json
    from editor.font_matcher import CALIBRATION_PATH

    data = json.loads(CALIBRATION_PATH.read_text(encoding="utf-8"))
    assert data["fonts_evaluated"] >= 12
    assert data["val_top1"] >= 0.85
    assert data["val_top3"] >= 0.95


def test_calibrated_glyph_matcher_identifies_exact_font() -> None:
    from editor.font_matcher import fit_font_size_to_height, load_calibrated_weights, rank_fonts_by_glyph_match

    fonts = list_installed_fonts()
    target_font = next(
        f for f in fonts if "arial" in f.family.lower() and "black" in f.style.lower()
    )
    img = Image.new("RGBA", (260, 100), (10, 10, 12, 255))
    d = ImageDraw.Draw(img)
    d.text((20, 20), "$15", fill=(249, 115, 22, 255), font=ImageFont.truetype(str(target_font.path), size=48))
    arr = np.asarray(img, dtype=np.uint8)

    weights = load_calibrated_weights()
    assert abs(sum(weights.values()) - 1.0) < 0.05

    matches = rank_fonts_by_glyph_match(
        arr, (10, 10, 240, 90), "$15", fonts, bg_rgba=(10, 10, 12, 255), limit=5
    )
    assert len(matches) >= 1
    assert matches[0].font_path == target_font.path
    assert matches[0].match_pct >= 80

    fitted = fit_font_size_to_height(target_font.path, "$20", target_height=36)
    f_obj = ImageFont.truetype(str(target_font.path), size=fitted)
    bb = f_obj.getbbox("$20")
    assert abs((bb[3] - bb[1]) - 36) <= 2


def test_dominant_color_avoids_bicolor_averaging() -> None:
    from editor.text_detect import analyze_region_style

    arr = np.full((60, 160, 4), (10, 10, 10, 255), dtype=np.uint8)
    # 70% blanco + 30% rojo -> debe devolver blanco dominante, NO rosa promediado
    arr[15:45, 20:90] = (252, 252, 252, 255)
    arr[15:45, 95:125] = (239, 35, 60, 255)
    fg, bg, bg_std, _gh, _gw, _sw = analyze_region_style(arr, 15, 10, 130, 50)
    assert fg[0] > 235 and fg[1] > 235 and fg[2] > 235
    assert bg[:3] == (10, 10, 10)
    assert bg_std < 1.0


def test_stroke_width_estimation_and_auto_stroke_matching() -> None:
    from editor.font_matcher import estimate_stroke_extra_px
    from editor.text_detect import estimate_stroke_width

    # Comparar trazo fino vs trazo grueso
    thin = np.zeros((80, 80), dtype=bool)
    thin[10:70, 38:42] = True  # grosor 4 px
    thick = np.zeros((80, 80), dtype=bool)
    thick[10:70, 32:48] = True  # grosor 16 px

    sw_thin = estimate_stroke_width(thin)
    sw_thick = estimate_stroke_width(thick)
    assert sw_thick > sw_thin * 2.5

    fonts = list_installed_fonts()
    regular = next(
        f for f in fonts if "arial" in f.family.lower() and "regular" in f.style.lower()
    )
    extra = estimate_stroke_extra_px(regular.path, "$15", font_size=48, target_stroke_px=14.0)
    assert extra >= 1


def test_live_editor_has_no_preview_button_and_updates_live(qtbot) -> None:
    from PySide6.QtWidgets import QPushButton
    from ui.editor_dialog import TextEditorDialog

    arr = np.full((120, 240, 4), (12, 12, 14, 255), dtype=np.uint8)
    arr[40:80, 60:180] = (249, 115, 22, 255)
    dlg = TextEditorDialog(arr)
    qtbot.addWidget(dlg)

    btn_texts = [b.text().lower() for b in dlg.findChildren(QPushButton)]
    assert not any("previsualizar" in t or "vista previa" in t for t in btn_texts)

    # Seleccionar caja y cambiar texto -> debe actualizar _live_rgba al instante
    dlg._select_box((50, 30, 190, 90), "$15", (249, 115, 22, 255), (12, 12, 14, 255), 42, 40, 8.0)
    before = dlg._live_rgba.copy()
    dlg.txt_new.setText("$99")
    qtbot.waitUntil(lambda: not np.array_equal(dlg._live_rgba, before), timeout=1000)


def test_roi_ocr_scans_only_selected_box(qtbot) -> None:
    from ui.editor_dialog import TextEditorDialog

    fonts = list_installed_fonts()
    font_path = next(f.path for f in fonts if "arial" in f.family.lower() and "bold" in f.style.lower())
    img = Image.new("RGBA", (420, 220), (12, 12, 14, 255))
    d = ImageDraw.Draw(img)
    font = ImageFont.truetype(str(font_path), size=48)
    d.text((20, 20), "Logo", fill=(250, 250, 250, 255), font=font)
    d.text((260, 20), "$15", fill=(249, 115, 22, 255), font=font)
    d.text((260, 130), "$60", fill=(249, 115, 22, 255), font=font)
    arr = np.asarray(img, dtype=np.uint8)

    roi_15 = (245, 10, 385, 90)
    regs = detect_text_regions(arr, min_confidence=0.2, roi=roi_15)
    assert len(regs) >= 1
    assert all("logo" not in r.text.lower() and "60" not in r.text for r in regs)
    assert any("15" in r.text for r in regs)
    for r in regs:
        assert roi_15[0] <= r.x0 < r.x1 <= roi_15[2]
        assert roi_15[1] <= r.y0 < r.y1 <= roi_15[3]

    dlg = TextEditorDialog(arr)
    qtbot.addWidget(dlg)
    assert not dlg.btn_ocr_roi.isEnabled()
    dlg._on_manual_box_drawn(ZoneRect(*roi_15))
    assert dlg.btn_ocr_roi.isEnabled()
    dlg._on_run_ocr_roi()
    qtbot.waitUntil(lambda: dlg.btn_ocr.isEnabled(), timeout=5000)
    assert "15" in dlg.txt_new.text()


def test_main_window_ui_screenshot_and_forbidden_words(qtbot) -> None:
    from PySide6.QtWidgets import QLabel, QPushButton
    from ui.main_window import MainWindow

    win = MainWindow()
    qtbot.addWidget(win)
    for w in win.findChildren(QLabel) + win.findChildren(QPushButton):
        txt = w.text().lower()
        assert "aprobado" not in txt
        assert "correcto" not in txt
