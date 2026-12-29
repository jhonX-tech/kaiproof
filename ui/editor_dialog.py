"""Diálogo de edición 100 % en vivo con OCR asíncrono, ajuste óptico y grosor automático."""

from __future__ import annotations

from pathlib import Path
from typing import Optional

import numpy as np
from PySide6.QtCore import QObject, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from core.models import ZoneRect
from editor.font_manager import (
    FontEntry,
    install_google_font,
    list_installed_fonts,
    pick_default_font_index,
    search_google_fonts,
    suggest_font_matches,
)
from editor.font_matcher import FontStyleProfile, classify_glyph_style
from editor.patcher import prepare_erased_background, render_text_on_background
from editor.text_detect import (
    DetectedTextRegion,
    analyze_region_style,
    detect_text_regions,
    extract_glyph_mask,
)
from ui.canvas import ImageViewport
from ui.i18n import tr
from ui.icons import make_icon
from ui.theme import ORANGE, TEXT_SECONDARY


class _OcrWorker(QObject):
    finished = Signal(list)
    failed = Signal(str)

    def __init__(self, rgba: np.ndarray, roi: Optional[tuple[int, int, int, int]] = None) -> None:
        super().__init__()
        self._rgba = rgba
        self._roi = roi

    def run(self) -> None:
        try:
            self.finished.emit(detect_text_regions(self._rgba, roi=self._roi))
        except Exception as exc:  # pragma: no cover
            self.failed.emit(str(exc))


class _FontTaskWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, *args, **kwargs) -> None:
        super().__init__()
        self._fn = fn
        self._args = args
        self._kwargs = kwargs

    def run(self) -> None:
        try:
            self.finished.emit(self._fn(*self._args, **self._kwargs))
        except Exception as exc:  # pragma: no cover
            self.failed.emit(str(exc))


class TextEditorDialog(QDialog):
    """Editor en vivo sobre un único lienzo (sin vista previa separada) con grosor automático."""

    def __init__(self, orig_rgba: np.ndarray, lang: str = "es", parent=None) -> None:
        super().__init__(parent)
        self._lang = lang
        self.setWindowTitle(tr(lang, "ed_title"))
        self.resize(1200, 760)

        self._orig_rgba = orig_rgba
        self._live_rgba: np.ndarray = orig_rgba.copy()
        self.result_rgba: Optional[np.ndarray] = None
        self.edited_zone: Optional[ZoneRect] = None

        self._detected: list[DetectedTextRegion] = []
        self._fonts: list[FontEntry] = list_installed_fonts()
        self._fg_rgba: tuple[int, int, int, int] = (255, 255, 255, 255)
        self._bg_rgba: tuple[int, int, int, int] = (0, 0, 0, 255)
        self._bg_override: Optional[tuple[int, int, int, int]] = None
        self._current_box: Optional[tuple[int, int, int, int]] = None
        self._dirty = False
        self.edited_zones: list[ZoneRect] = []
        self._current_glyph_h: int = 0
        self._current_stroke_px: float = 0.0
        self._current_style_profile: Optional[FontStyleProfile] = None

        # Caché de fondo limpio para actualizar cada pulsación de tecla en milisegundos
        self._erased_bg_cache: Optional[np.ndarray] = None
        self._updating_controls: bool = False

        self._ocr_thread: Optional[QThread] = None
        self._ocr_worker: Optional[_OcrWorker] = None
        self._last_ocr_was_roi: bool = False
        self._font_threads: list[tuple[QThread, _FontTaskWorker]] = []
        self._closing: bool = False

        # Timer de debounce para edición fluida en vivo
        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(45)
        self._live_timer.timeout.connect(self._render_live)

        self._build_ui()

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(10, 10, 10, 10)
        root.setSpacing(10)

        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        root.addWidget(splitter)

        # Izquierda: único lienzo de edición EN VIVO
        left_widget = QWidget()
        left = QVBoxLayout(left_widget)
        left.setContentsMargins(0, 0, 0, 0)

        top_bar = QHBoxLayout()
        lbl_hint = QLabel(tr(self._lang, "ed_hint"))
        lbl_hint.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
        self.chk_show_boxes = QCheckBox(tr(self._lang, "ed_show_boxes"))
        self.chk_show_boxes.setChecked(True)
        self.chk_show_boxes.toggled.connect(self._refresh_box_overlays)
        self.btn_fit = QPushButton(tr(self._lang, "ed_fit"))
        self.btn_fit.setIcon(make_icon("fit"))
        self.btn_fit.clicked.connect(self._on_fit_view)
        top_bar.addWidget(lbl_hint)
        top_bar.addStretch()
        top_bar.addWidget(self.chk_show_boxes)
        top_bar.addWidget(self.btn_fit)
        left.addLayout(top_bar)

        self.viewport = ImageViewport(allow_zone_drawing=True)
        self.viewport.set_image(self._orig_rgba)
        self.viewport.set_draw_mode(True)
        self.viewport.zone_drawn.connect(self._on_manual_box_drawn)
        left.addWidget(self.viewport, stretch=1)

        self.lbl_editor_status = QLabel(tr(self._lang, "ed_status_ready"))
        self.lbl_editor_status.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px; padding: 2px;")
        left.addWidget(self.lbl_editor_status)

        splitter.addWidget(left_widget)

        # Derecha: controles
        right_widget = QWidget()
        right_widget.setMinimumWidth(400)
        right_widget.setMaximumWidth(460)
        right = QVBoxLayout(right_widget)
        right.setContentsMargins(4, 0, 0, 0)

        # 1. OCR local asíncrono (solo caja seleccionada o todo el documento)
        box_ocr = QGroupBox(tr(self._lang, "ed_box_ocr"))
        ocr_l = QVBoxLayout(box_ocr)
        ocr_btns = QHBoxLayout()
        self.btn_ocr_roi = QPushButton(tr(self._lang, "ed_scan_box"))
        self.btn_ocr_roi.setIcon(make_icon("zone", ORANGE))
        self.btn_ocr_roi.setEnabled(False)
        self.btn_ocr_roi.setToolTip("Escanea únicamente las letras dentro del rectángulo que dibujaste")
        self.btn_ocr_roi.clicked.connect(self._on_run_ocr_roi)

        self.btn_ocr = QPushButton(tr(self._lang, "ed_scan_all"))
        self.btn_ocr.setIcon(make_icon("search"))
        self.btn_ocr.setToolTip("Escanea todos los textos de la imagen completa")
        self.btn_ocr.clicked.connect(self._on_run_ocr_full)

        ocr_btns.addWidget(self.btn_ocr_roi, stretch=1)
        ocr_btns.addWidget(self.btn_ocr, stretch=1)
        self.list_ocr = QListWidget()
        self.list_ocr.currentRowChanged.connect(self._on_ocr_selected)
        ocr_l.addLayout(ocr_btns)
        ocr_l.addWidget(self.list_ocr)
        right.addWidget(box_ocr, stretch=1)

        # 2. Edición en vivo
        box_edit = QGroupBox(tr(self._lang, "ed_box_edit"))
        form = QFormLayout(box_edit)
        self.txt_new = QLineEdit()
        self.txt_new.setPlaceholderText("...")
        self.txt_new.textChanged.connect(self._schedule_live_render)

        self.combo_font = QComboBox()
        self._populate_fonts_combo(self._fonts)
        if self._fonts:
            self.combo_font.setCurrentIndex(pick_default_font_index(self._fonts))
        self.combo_font.currentIndexChanged.connect(self._schedule_live_render)

        size_row = QHBoxLayout()
        self.spin_size = QSpinBox()
        self.spin_size.setRange(6, 400)
        self.spin_size.setValue(36)
        self.spin_size.valueChanged.connect(self._on_manual_size_changed)
        self.chk_autofit = QCheckBox(tr(self._lang, "ed_autofit"))
        self.chk_autofit.setChecked(True)
        self.chk_autofit.toggled.connect(self._schedule_live_render)
        size_row.addWidget(self.spin_size, stretch=1)
        size_row.addWidget(self.chk_autofit)

        stroke_row = QHBoxLayout()
        self.spin_stroke = QSpinBox()
        self.spin_stroke.setRange(0, 12)
        self.spin_stroke.setValue(0)
        self.spin_stroke.setSuffix(" px")
        self.spin_stroke.valueChanged.connect(self._on_manual_stroke_changed)
        self.chk_autostroke = QCheckBox(tr(self._lang, "ed_autostroke"))
        self.chk_autostroke.setChecked(True)
        self.chk_autostroke.setToolTip("Mide el grosor real del texto original y lo iguala automáticamente")
        self.chk_autostroke.toggled.connect(self._schedule_live_render)
        stroke_row.addWidget(self.spin_stroke, stretch=1)
        stroke_row.addWidget(self.chk_autostroke)

        self.lbl_stroke_info = QLabel("Grosor: —  |  Estilo: —")
        self.lbl_stroke_info.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px;")

        offs = QHBoxLayout()
        self.spin_ox = QSpinBox()
        self.spin_ox.setRange(-200, 200)
        self.spin_ox.valueChanged.connect(self._schedule_live_render)
        self.spin_oy = QSpinBox()
        self.spin_oy.setRange(-200, 200)
        self.spin_oy.valueChanged.connect(self._schedule_live_render)
        self.combo_align = QComboBox()
        self.combo_align.addItems(["center", "left", "right"])
        self.combo_align.currentIndexChanged.connect(self._schedule_live_render)
        offs.addWidget(QLabel("X:"))
        offs.addWidget(self.spin_ox)
        offs.addWidget(QLabel("Y:"))
        offs.addWidget(self.spin_oy)
        offs.addWidget(self.combo_align)

        colors_row = QHBoxLayout()
        self.btn_color = QPushButton(tr(self._lang, "ed_color_text"))
        self.btn_color.clicked.connect(self._on_pick_color)
        self.btn_bg_color = QPushButton("Fondo (auto)")
        self.btn_bg_color.clicked.connect(self._on_pick_bg_color)
        colors_row.addWidget(self.btn_color)
        colors_row.addWidget(self.btn_bg_color)

        self.chk_inpaint = QCheckBox(tr(self._lang, "ed_inpaint"))
        self.chk_inpaint.setChecked(True)
        self.chk_inpaint.toggled.connect(self._on_bg_option_changed)

        form.addRow(tr(self._lang, "ed_live_text"), self.txt_new)
        form.addRow(tr(self._lang, "ed_font"), self.combo_font)
        form.addRow(tr(self._lang, "ed_size"), size_row)
        form.addRow(tr(self._lang, "ed_stroke"), stroke_row)
        form.addRow("", self.lbl_stroke_info)
        form.addRow(tr(self._lang, "ed_pos_align"), offs)
        form.addRow(tr(self._lang, "ed_colors"), colors_row)
        form.addRow("", self.chk_inpaint)
        right.addWidget(box_edit)

        # 3. Fuentes desde Internet
        box_web = QGroupBox(tr(self._lang, "ed_box_web"))
        web_l = QVBoxLayout(box_web)
        row_s = QHBoxLayout()
        self.txt_font_query = QLineEdit()
        self.txt_font_query.setPlaceholderText(tr(self._lang, "ed_web_ph"))
        self.txt_font_query.returnPressed.connect(self._on_search_web_fonts)
        self.btn_search_web = QPushButton(tr(self._lang, "ed_search"))
        self.btn_search_web.setIcon(make_icon("search"))
        self.btn_search_web.clicked.connect(self._on_search_web_fonts)
        self.btn_similar_web = QPushButton(tr(self._lang, "ed_similar"))
        self.btn_similar_web.clicked.connect(self._on_search_similar_web_fonts)
        row_s.addWidget(self.txt_font_query, stretch=2)
        row_s.addWidget(self.btn_search_web)
        row_s.addWidget(self.btn_similar_web)

        row_i = QHBoxLayout()
        self.combo_web_fonts = QComboBox()
        self.combo_weight = QComboBox()
        self.combo_weight.addItems(["700", "400", "800", "900"])
        self.btn_install_web = QPushButton(tr(self._lang, "ed_install"))
        self.btn_install_web.clicked.connect(self._on_install_web_font)
        row_i.addWidget(self.combo_web_fonts, stretch=2)
        row_i.addWidget(self.combo_weight)
        row_i.addWidget(self.btn_install_web)

        web_l.addLayout(row_s)
        web_l.addLayout(row_i)
        right.addWidget(box_web)

        # Confirmar (sin botón de vista previa: todo es en vivo)
        btns = QHBoxLayout()
        self.btn_cancel = QPushButton(tr(self._lang, "btn_cancel"))
        self.btn_cancel.clicked.connect(self.reject)
        self.btn_apply = QPushButton(tr(self._lang, "ed_apply_audit"))
        self.btn_apply.setProperty("accent", "primary")
        self.btn_apply.setIcon(make_icon("diff", "#09090b"))
        self.btn_apply.clicked.connect(self._on_apply)
        btns.addWidget(self.btn_cancel)
        btns.addWidget(self.btn_apply, stretch=1)
        right.addLayout(btns)

        splitter.addWidget(right_widget)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        self._on_fit_view()

    def _on_fit_view(self) -> None:
        if not self.viewport.sceneRect().isEmpty():
            self.viewport.fitInView(self.viewport.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _populate_fonts_combo(
        self,
        fonts: list[FontEntry],
        match_pcts: Optional[dict[Path, int]] = None,
    ) -> None:
        self.combo_font.blockSignals(True)
        self.combo_font.clear()
        for f in fonts:
            label = f.display_name
            if match_pcts and f.path in match_pcts:
                label = f"[{match_pcts[f.path]}%] {label}"
            self.combo_font.addItem(label, userData=f)
        self.combo_font.blockSignals(False)

    def _refresh_box_overlays(self) -> None:
        if not self.chk_show_boxes.isChecked():
            self.viewport.set_zones([], show_labels=False)
            return
        all_zones = [ZoneRect(r.x0, r.y0, r.x1, r.y1, label=r.text) for r in self._detected]
        sel_idx = None
        if self._current_box is not None:
            sel_zone = ZoneRect(*self._current_box, label=self.txt_new.text() or "Selección")
            matched_idx = next(
                (i for i, z in enumerate(all_zones) if (z.x0, z.y0, z.x1, z.y1) == self._current_box),
                None,
            )
            if matched_idx is not None:
                sel_idx = matched_idx
            else:
                all_zones.append(sel_zone)
                sel_idx = len(all_zones) - 1
        self.viewport.set_zones(all_zones, show_labels=False, selected_index=sel_idx)

    def _on_run_ocr_roi(self) -> None:
        if self._current_box is None:
            QMessageBox.information(
                self, "Sin caja seleccionada", "Primero encierra las letras con un rectángulo en el lienzo."
            )
            return
        self._start_ocr(roi=self._current_box)

    def _on_run_ocr_full(self) -> None:
        self._start_ocr(roi=None)

    def _on_run_ocr(self) -> None:
        # Si el usuario ya encerró una caja, escanear SOLO esa caja; si no, todo el documento
        self._start_ocr(roi=self._current_box)

    def _ocr_is_running(self) -> bool:
        if self._ocr_thread is None:
            return False
        try:
            return bool(self._ocr_thread.isRunning())
        except RuntimeError:
            self._ocr_thread = None
            self._ocr_worker = None
            return False

    def _start_ocr(self, roi: Optional[tuple[int, int, int, int]]) -> None:
        if self._ocr_is_running():
            return
        self._last_ocr_was_roi = roi is not None
        self.btn_ocr.setEnabled(False)
        self.btn_ocr_roi.setEnabled(False)
        if roi is not None:
            self.btn_ocr_roi.setText(tr(self._lang, "ed_scanning"))
            self.lbl_editor_status.setText(tr(self._lang, "ed_scanning"))
        else:
            self.btn_ocr.setText(tr(self._lang, "ed_scanning"))
            self.lbl_editor_status.setText(tr(self._lang, "ed_scanning"))

        thread = QThread(self)
        worker = _OcrWorker(self._orig_rgba, roi=roi)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_ocr_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self._on_ocr_failed, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        self._ocr_thread = thread
        self._ocr_worker = worker
        thread.start()

    def _on_ocr_finished(self, regions: list[DetectedTextRegion]) -> None:
        if self._closing:
            return
        self.btn_ocr.setEnabled(True)
        self.btn_ocr.setText(tr(self._lang, "ed_scan_all"))
        self.btn_ocr_roi.setEnabled(self._current_box is not None)
        self.btn_ocr_roi.setText(tr(self._lang, "ed_scan_box"))
        self._detected = regions
        self.list_ocr.clear()
        for r in self._detected:
            self.list_ocr.addItem(
                QListWidgetItem(
                    f'"{r.text}" | {r.confidence:.0%} | grosor {r.stroke_width_px:.1f} px'
                )
            )
        self._refresh_box_overlays()

        if self._last_ocr_was_roi and len(self._detected) == 1 and self._current_box is not None:
            r = self._detected[0]
            self._select_box(
                self._current_box,
                r.text,
                r.fg_rgba,
                r.bg_rgba,
                r.estimated_font_size,
                r.glyph_height,
                r.stroke_width_px,
            )
            self.lbl_editor_status.setText(
                f'Detectado en la caja: "{r.text}" ({r.confidence:.0%}) | Grosor: {r.stroke_width_px:.1f} px'
            )
            return

        scope = tr(self._lang, "ed_scope_box" if self._last_ocr_was_roi else "ed_scope_img")
        self.lbl_editor_status.setText(
            tr(self._lang, "ed_ocr_done", count=len(self._detected), scope=scope)
        )
        if not self._detected:
            QMessageBox.information(
                self, "OCR", tr(self._lang, "ed_ocr_done", count=0, scope=scope)
            )

    def _on_ocr_failed(self, msg: str) -> None:
        if self._closing:
            return
        self.btn_ocr.setEnabled(True)
        self.btn_ocr.setText(tr(self._lang, "ed_scan_all"))
        self.btn_ocr_roi.setEnabled(self._current_box is not None)
        self.btn_ocr_roi.setText(tr(self._lang, "ed_scan_box"))
        self.lbl_editor_status.setText(tr(self._lang, "ed_ocr_failed"))
        QMessageBox.critical(self, tr(self._lang, "ed_ocr_failed"), msg)

    def _on_ocr_selected(self, row: int) -> None:
        if row < 0 or row >= len(self._detected):
            return
        r = self._detected[row]
        self._select_box(
            (r.x0, r.y0, r.x1, r.y1),
            r.text,
            r.fg_rgba,
            r.bg_rgba,
            r.estimated_font_size,
            r.glyph_height,
            r.stroke_width_px,
        )

    def _on_manual_box_drawn(self, rect: ZoneRect) -> None:
        fg, bg, _std, gh, _gw, stroke_px = analyze_region_style(
            self._orig_rgba, rect.x0, rect.y0, rect.x1, rect.y1
        )
        est = max(8, int(round(gh * 1.32)))
        self._select_box((rect.x0, rect.y0, rect.x1, rect.y1), "", fg, bg, est, gh, stroke_px)

    def _select_box(
        self,
        box: tuple[int, int, int, int],
        text: str,
        fg_rgba: tuple[int, int, int, int],
        bg_rgba: tuple[int, int, int, int],
        est_size: int,
        glyph_h: int,
        stroke_px: float,
    ) -> None:
        if self._dirty and self._current_box not in (None, box):
            # Consolidar la caja anterior antes de pasar a la siguiente
            self._live_timer.stop()
            self._render_live()
            self._orig_rgba = self._live_rgba.copy()
            self.edited_zones.append(ZoneRect(*self._current_box, label=self.txt_new.text() or "Texto editado"))
            self._dirty = False
        self._current_box = box
        self.btn_ocr_roi.setEnabled(True)
        self._fg_rgba = fg_rgba
        self._bg_rgba = bg_rgba
        self._bg_override = None
        self._current_glyph_h = glyph_h
        self._current_stroke_px = stroke_px

        self._updating_controls = True
        self.txt_new.setText(text)
        self.spin_size.setValue(est_size)
        self.spin_ox.setValue(0)
        self.spin_oy.setValue(0)
        self._update_color_buttons()
        self._updating_controls = False

        # Analizar perfil tipográfico real (Serif / Sans Serif, peso, cursiva)
        glyph_mask = extract_glyph_mask(self._orig_rgba, box[0], box[1], box[2], box[3], bg_rgba)
        self._current_style_profile = classify_glyph_style(glyph_mask) if np.any(glyph_mask) else None
        if self._current_style_profile is not None:
            pw = self._current_style_profile.preferred_google_weight
            if pw in ("400", "700", "800", "900"):
                self.combo_weight.setCurrentText(pw)

        self._rebuild_erased_bg_cache()
        self._refresh_box_overlays()

        prev_font = self.combo_font.currentData()
        prev_font_path = prev_font.path if prev_font is not None else None
        matches = suggest_font_matches(
            self._orig_rgba, box, self._fonts, bg_rgba, text=text, limit=25
        )
        by_path = {f.path: f for f in self._fonts}
        pct_map = {m.font_path: m.match_pct for m in matches}
        suggested = [by_path[m.font_path] for m in matches if m.font_path in by_path]
        rest = [f for f in self._fonts if f not in suggested]
        combined = suggested + rest
        self._populate_fonts_combo(combined, match_pcts=pct_map)
        if not matches and prev_font_path is not None:
            keep_idx = next((i for i, f in enumerate(combined) if f.path == prev_font_path), 0)
            self.combo_font.blockSignals(True)
            self.combo_font.setCurrentIndex(keep_idx)
            self.combo_font.blockSignals(False)

        self._render_live()

        style_txt = self._current_style_profile.summary_es if self._current_style_profile else "—"
        if matches:
            top = matches[0]
            self.lbl_editor_status.setText(
                f"En vivo | {style_txt} | Top: {top.family} ({top.style}) — {top.match_pct}%"
            )
        else:
            self.lbl_editor_status.setText(
                f"En vivo | Estilo: {style_txt} | Grosor: {stroke_px:.1f} px"
            )

    def _rebuild_erased_bg_cache(self) -> None:
        if self._current_box is None:
            self._erased_bg_cache = None
            return
        x0, y0, x1, y1 = self._current_box
        clean, gh, stroke_px = prepare_erased_background(
            self._orig_rgba,
            x0,
            y0,
            x1,
            y1,
            bg_rgba=self._bg_override,
            use_inpaint=self.chk_inpaint.isChecked(),
        )
        self._erased_bg_cache = clean
        if gh > 0:
            self._current_glyph_h = gh
        if stroke_px > 0:
            self._current_stroke_px = stroke_px

    def _on_bg_option_changed(self) -> None:
        self._rebuild_erased_bg_cache()
        self._schedule_live_render()

    def _on_manual_size_changed(self) -> None:
        if self._updating_controls:
            return
        # Si el usuario ajusta el tamaño manualmente, desactivar auto-tamaño para no rebotar
        if self.chk_autofit.isChecked():
            self.chk_autofit.blockSignals(True)
            self.chk_autofit.setChecked(False)
            self.chk_autofit.blockSignals(False)
        self._schedule_live_render()

    def _on_manual_stroke_changed(self) -> None:
        if self._updating_controls:
            return
        # Si el usuario mueve el control de grosor manualmente, respetar su ajuste
        if self.chk_autostroke.isChecked():
            self.chk_autostroke.blockSignals(True)
            self.chk_autostroke.setChecked(False)
            self.chk_autostroke.blockSignals(False)
        self._schedule_live_render()

    def _schedule_live_render(self) -> None:
        if self._updating_controls or self._current_box is None:
            return
        self._dirty = True
        self._live_timer.start()

    def _render_live(self) -> None:
        if self._current_box is None:
            return
        if self._erased_bg_cache is None:
            self._rebuild_erased_bg_cache()
        assert self._erased_bg_cache is not None

        font_entry: Optional[FontEntry] = self.combo_font.currentData()
        font_path = font_entry.path if font_entry is not None else None
        x0, y0, x1, y1 = self._current_box

        edited, eff_size, eff_stroke = render_text_on_background(
            orig_rgba=self._orig_rgba,
            erased_bg_rgba=self._erased_bg_cache,
            x0=x0,
            y0=y0,
            x1=x1,
            y1=y1,
            new_text=self.txt_new.text(),
            font_path=font_path,
            font_size=self.spin_size.value(),
            fg_rgba=self._fg_rgba,
            offset_x=self.spin_ox.value(),
            offset_y=self.spin_oy.value(),
            auto_fit=self.chk_autofit.isChecked(),
            target_glyph_height=self._current_glyph_h,
            alignment=self.combo_align.currentText(),
            stroke_width=self.spin_stroke.value(),
            auto_stroke=self.chk_autostroke.isChecked(),
            target_stroke_px=self._current_stroke_px,
        )

        self._updating_controls = True
        if self.chk_autofit.isChecked() and self.spin_size.value() != eff_size:
            self.spin_size.setValue(eff_size)
        if self.chk_autostroke.isChecked() and self.spin_stroke.value() != eff_stroke:
            self.spin_stroke.setValue(eff_stroke)
        self._updating_controls = False

        style_short = self._current_style_profile.summary_es if self._current_style_profile else "—"
        self.lbl_stroke_info.setText(
            f"Grosor: {self._current_stroke_px:.1f} px (+{eff_stroke}) | {style_short}"
        )

        self._live_rgba = edited
        self.viewport.set_image(edited)

    def _update_color_buttons(self) -> None:
        r, g, b, _ = self._fg_rgba
        fg_txt = "#09090b" if (r + g + b) > 384 else "#ffffff"
        self.btn_color.setStyleSheet(
            f"background-color: rgb({r},{g},{b}); color: {fg_txt}; border: 1px solid #52525b;"
        )
        br, bg, bb, _ = self._bg_override if self._bg_override else self._bg_rgba
        bg_txt = "#09090b" if (br + bg + bb) > 384 else "#ffffff"
        lbl = "Fondo (manual)" if self._bg_override else "Fondo (auto)"
        self.btn_bg_color.setText(lbl)
        self.btn_bg_color.setStyleSheet(
            f"background-color: rgb({br},{bg},{bb}); color: {bg_txt}; border: 1px solid #52525b;"
        )

    def _on_pick_color(self) -> None:
        r, g, b, a = self._fg_rgba
        col = QColorDialog.getColor(QColor(r, g, b, a), self, "Color del texto")
        if col.isValid():
            self._fg_rgba = (col.red(), col.green(), col.blue(), 255)
            self._update_color_buttons()
            self._schedule_live_render()

    def _on_pick_bg_color(self) -> None:
        base = self._bg_override if self._bg_override else self._bg_rgba
        col = QColorDialog.getColor(QColor(*base), self, "Color de fondo")
        if col.isValid():
            self._bg_override = (col.red(), col.green(), col.blue(), 255)
            self._update_color_buttons()
            self._rebuild_erased_bg_cache()
            self._schedule_live_render()

    def _set_web_buttons_enabled(self, enabled: bool) -> None:
        self.btn_search_web.setEnabled(enabled)
        self.btn_similar_web.setEnabled(enabled)
        self.btn_install_web.setEnabled(enabled)

    def _run_font_task(self, fn, on_ok, on_err, *args, **kwargs) -> None:
        self._set_web_buttons_enabled(False)
        thread = QThread(self)
        worker = _FontTaskWorker(fn, *args, **kwargs)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)

        def _handle_ok(result) -> None:
            if not self._closing:
                self._set_web_buttons_enabled(True)
                on_ok(result)

        def _handle_err(msg: str) -> None:
            if not self._closing:
                self._set_web_buttons_enabled(True)
                on_err(msg)

        def _cleanup() -> None:
            self._font_threads = [p for p in self._font_threads if p[0] is not thread]
            worker.deleteLater()
            thread.deleteLater()

        worker.finished.connect(_handle_ok, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(_handle_err, Qt.ConnectionType.QueuedConnection)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(_cleanup, Qt.ConnectionType.QueuedConnection)
        self._font_threads.append((thread, worker))
        thread.start()

    def _on_search_web_fonts(self) -> None:
        q = self.txt_font_query.text().strip()

        def _ok(matches) -> None:
            self.combo_web_fonts.clear()
            for m in matches:
                self.combo_web_fonts.addItem(f"{m['family']} ({m['category']})", userData=m["family"])
            label_q = f"'{q}'" if q else "populares"
            self.lbl_editor_status.setText(f"Google Fonts: {len(matches)} fuentes {label_q}.")
            if not matches:
                QMessageBox.information(self, "Google Fonts", "No se encontraron fuentes con ese nombre.")

        def _err(msg: str) -> None:
            QMessageBox.critical(self, "Error de red", f"No se pudo consultar Google Fonts:\n{msg}")

        self._run_font_task(search_google_fonts, _ok, _err, q, limit=25)

    def _on_search_similar_web_fonts(self) -> None:
        cat = self._current_style_profile.category if self._current_style_profile else None

        def _ok(matches) -> None:
            self.combo_web_fonts.clear()
            for m in matches:
                self.combo_web_fonts.addItem(f"{m['family']} ({m['category']})", userData=m["family"])
            cat_lbl = cat or "populares"
            self.lbl_editor_status.setText(
                f"Google Fonts ({cat_lbl}): {len(matches)} sugerencias ordenadas por popularidad."
            )

        def _err(msg: str) -> None:
            QMessageBox.critical(self, "Error de red", f"No se pudo consultar Google Fonts:\n{msg}")

        self._run_font_task(search_google_fonts, _ok, _err, "", category=cat, limit=25)

    def _on_install_web_font(self) -> None:
        family = self.combo_web_fonts.currentData()
        if not family:
            return
        weight = self.combo_weight.currentText()

        def _ok(entry: FontEntry) -> None:
            self._dirty = self._current_box is not None
            self._fonts = [entry] + [f for f in self._fonts if f.path != entry.path]
            self._populate_fonts_combo(self._fonts)
            self.combo_font.setCurrentIndex(0)
            self._render_live()
            self.lbl_editor_status.setText(f"Fuente instalada y aplicada en vivo: {entry.display_name}")
            QMessageBox.information(self, "Fuente instalada", f"Instalada y lista: {entry.display_name}")

        def _err(msg: str) -> None:
            QMessageBox.critical(self, "Error al instalar fuente", msg)

        self._run_font_task(install_google_font, _ok, _err, family, weight=weight)

    def _on_apply(self) -> None:
        if self._current_box is None:
            QMessageBox.warning(self, "Sin selección", "Selecciona una caja de texto o dibuja una primero.")
            return
        self._live_timer.stop()
        if self._dirty or not self.edited_zones:
            self._render_live()
            self.result_rgba = self._live_rgba.copy()
            self.edited_zones.append(ZoneRect(*self._current_box, label=self.txt_new.text() or "Texto editado"))
        else:
            self.result_rgba = self._orig_rgba.copy()
        self.edited_zone = self.edited_zones[-1]
        self.accept()

    def closeEvent(self, event) -> None:
        self._closing = True
        self._live_timer.stop()
        if self._ocr_is_running():
            try:
                assert self._ocr_thread is not None
                self._ocr_thread.quit()
                self._ocr_thread.wait(2000)
            except RuntimeError:
                pass
        for thread, _worker in list(self._font_threads):
            try:
                thread.quit()
                thread.wait(1500)
            except RuntimeError:
                pass
        super().closeEvent(event)
