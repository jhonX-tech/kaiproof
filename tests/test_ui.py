"""Pruebas de interfaz PySide6 (visor, zonas, revisión y reglas de lenguaje)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

from core.models import AuditStatus, ReviewState, ZoneRect
from ui.main_window import MainWindow


def test_main_window_workflow_and_no_forbidden_words(qtbot, tmp_path: Path) -> None:
    win = MainWindow()
    qtbot.addWidget(win)

    # Regla 5: nunca mostrar "aprobado" ni "correcto"
    for widget in win.findChildren(type(win.lbl_status)) + win.findChildren(type(win.btn_load_orig)):
        txt = widget.text().lower()
        assert "aprobado" not in txt
        assert "correcto" not in txt

    p_orig = tmp_path / "o.png"
    p_corr = tmp_path / "c.png"
    a = np.zeros((20, 20, 4), dtype=np.uint8)
    a[:, :] = (10, 20, 30, 255)
    b = a.copy()
    b[2, 2] = (200, 20, 30, 255)
    Image.fromarray(a, mode="RGBA").save(p_orig)
    Image.fromarray(b, mode="RGBA").save(p_corr)

    win._load_original_file(p_orig)
    win._on_zone_drawn(ZoneRect(0, 0, 5, 5))
    win._load_corrected_file(p_corr)

    qtbot.waitUntil(lambda: win._diff_result is not None, timeout=3000)
    assert win._diff_result.status == AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA
    assert win.list_regions.count() == 1

    # Cambiar estado de revisión a "revisada"
    win.list_regions.setCurrentRow(0)
    win.combo_rev_state.setCurrentText(ReviewState.REVISADA.value)
    win._on_apply_review_state()
    assert win._diff_result.regions[0].review_state == ReviewState.REVISADA

    # Cambiar modos de vista
    for idx in range(4):
        win.combo_view.setCurrentIndex(idx)
    win._blink_timer.stop()


def test_theme_toggle_about_dialog_and_jhonx_tech_signature(qtbot) -> None:
    from ui.about_dialog import AboutDialog

    win = MainWindow()
    qtbot.addWidget(win)
    assert "jhonX-tech" in win.lbl_signature.text()
    assert "jhonX-tech" in win.windowTitle()

    # Alternar Claro / Oscuro
    initial = win._theme_mode
    win._on_toggle_theme()
    assert win._theme_mode != initial
    # Restaurar a oscuro por defecto (jhonX-tech)
    win._theme_mode = "dark"
    win._settings.setValue("theme", "dark")
    win._apply_theme("dark")

    dlg = AboutDialog(win._logo_pixmap, parent=win)
    qtbot.addWidget(dlg)
    assert "jhonX-tech" in dlg.windowTitle()


def test_single_theme_control_and_three_languages_es_en_ja(qtbot) -> None:
    from ui.i18n import TRANSLATIONS

    # Verificar paridad exacta de claves entre ES, EN y JA
    es_keys = set(TRANSLATIONS["es"].keys())
    assert set(TRANSLATIONS["en"].keys()) == es_keys
    assert set(TRANSLATIONS["ja"].keys()) == es_keys

    # Regla 5 en los 3 idiomas (excluyendo la nota legal de descargo)
    forbidden = ("aprobado", "correcto", "approved", "correct", "承認", "正しい")
    for lang_code, table in TRANSLATIONS.items():
        for k, val in table.items():
            if k == "about_note":
                continue
            low = val.lower()
            for word in forbidden:
                assert word not in low, f"Palabra prohibida '{word}' en {lang_code}.{k}: {val}"

    win = MainWindow()
    qtbot.addWidget(win)

    # No debe existir opción duplicada de tema dentro del menú "⋯"
    more_texts = [a.text().lower() for a in win._more_menu.actions()]
    assert not any("tema" in t or "claro" in t or "oscuro" in t or "theme" in t for t in more_texts)

    # Probar cambio dinámico ES -> EN -> JA -> ES
    win.combo_lang.setCurrentIndex(1)  # EN
    assert win.btn_load_orig.text() == "Open"
    win.combo_lang.setCurrentIndex(2)  # JA
    assert win.btn_load_orig.text() == "開く"
    win.combo_lang.setCurrentIndex(0)  # ES
    assert win.btn_load_orig.text() == "Abrir"
