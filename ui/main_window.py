"""Ventana principal simplificada y moderna de KaiProof v0.2 (jhonX-tech)."""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path
from typing import Optional

import cv2
import numpy as np
from PIL import Image
from PySide6.QtCore import QSettings, Qt, QTimer
from PySide6.QtGui import QAction, QDragEnterEvent, QDropEvent, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.diff_render import render_category_map_rgba
from core.models import (
    APP_VERSION,
    AuditStatus,
    DiffResult,
    MetadataComparison,
    PixelCategory,
    PngMetadata,
    ReviewState,
    ZoneRect,
)
from core.png_inspect import (
    InsufficientMemoryError,
    PngValidationError,
    compare_metadata,
)
from core.zones import build_zone_mask
from io_formats.converter import (
    OPEN_FILE_FILTER,
    SUPPORTED_OPEN_EXTENSIONS,
    FormatIOError,
    load_image_any_format,
    save_image_any_format,
    save_png_preserving_metadata,
)
from project.archive import KaiproofArchiveError, load_kaiproof, save_kaiproof
from report.exporter import export_report
from ui.about_dialog import AboutDialog
from ui.canvas import ImageViewport
from ui.editor_dialog import TextEditorDialog
from ui.i18n import SUPPORTED_LANGS, tr
from ui.icons import make_crown_pixmap, make_icon
from ui.metadata_dialog import MetadataDialog
from ui.theme import (
    BG_CARD,
    BG_INNER,
    BG_RAIL,
    BORDER_SUBTLE,
    DARK_STYLESHEET,
    GREEN_ZONE,
    ORANGE,
    ORANGE_TEXT,
    RED_ACCENT,
    TEXT_SECONDARY,
    YELLOW_TOL,
    get_stylesheet,
)
from ui.worker import CompareWorker, start_compare_thread

_CAT_SHORT = {
    PixelCategory.IN_ZONE_GT_T: "[/] Verde (Dentro > T)",
    PixelCategory.OUT_ZONE_GT_T: "[\\] Rojo (Fuera > T)",
    PixelCategory.OUT_ZONE_LE_T: "[=] Amarillo rayas (Fuera 1..T)",
    PixelCategory.IN_ZONE_LE_T: "[.] Amarillo puntos (Dentro 1..T)",
}

_STATUS_COLOR = {
    AuditStatus.NO_CONCLUYENTE: YELLOW_TOL,
    AuditStatus.DIFERENCIAS_FUERA_DE_ZONA: RED_ACCENT,
    AuditStatus.CAMBIOS_TENUES_FUERA_DE_ZONA: YELLOW_TOL,
    AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA: GREEN_ZONE,
    AuditStatus.DIFERENCIAS_BAJO_TOLERANCIA: YELLOW_TOL,
    AuditStatus.SIN_DIFERENCIAS: "#38bdf8",
}


def resolve_asset_path(rel_path: str) -> Path:
    """Resuelve rutas de assets tanto en desarrollo como dentro de PyInstaller."""
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        return Path(sys._MEIPASS) / rel_path
    return Path(__file__).resolve().parent.parent / rel_path


class MainWindow(QMainWindow):
    """Interfaz limpia, moderna y multiformato (PNG, JPG, PDF, PSD, AI) de KaiProof v0.2."""

    def __init__(self) -> None:
        super().__init__()
        self._settings = QSettings("jhonX-tech", "KaiProof")
        saved_theme = str(self._settings.value("theme", "dark"))
        self._theme_mode: str = saved_theme if saved_theme in ("dark", "light") else "dark"
        saved_lang = str(self._settings.value("lang", "es"))
        self._lang: str = saved_lang if saved_lang in ("es", "en", "ja") else "es"

        self.setWindowTitle(f"KaiProof v{APP_VERSION} — jhonX-tech")
        self.resize(1280, 800)
        self.setStyleSheet(get_stylesheet(self._theme_mode))
        self.setAcceptDrops(True)

        logo_png = resolve_asset_path("assets/kaiproof_logo.png")
        if logo_png.is_file():
            self.setWindowIcon(QIcon(str(logo_png)))
            self._logo_pixmap = QPixmap(str(logo_png))
        else:
            self._logo_pixmap = make_crown_pixmap(128)

        self._orig_path: Optional[Path] = None
        self._corr_path: Optional[Path] = None
        self._orig_meta: Optional[PngMetadata] = None
        self._corr_meta: Optional[PngMetadata] = None
        self._meta_cmp: Optional[MetadataComparison] = None
        self._orig_rgba: Optional[np.ndarray] = None
        self._corr_rgba: Optional[np.ndarray] = None
        self._diff_rgba: Optional[np.ndarray] = None

        self._zones: list[ZoneRect] = []
        self._previous_zone_mask: Optional[np.ndarray] = None
        self._diff_result: Optional[DiffResult] = None
        self._pending_region_states: dict[int, ReviewState] = {}
        self._prev_region_box_states: dict[tuple[PixelCategory, int, int, int, int], ReviewState] = {}

        self._active_threads: list = []
        self._worker_thread = None
        self._worker: Optional[CompareWorker] = None
        self._compare_gen: int = 0
        self._temp_dirs: list[tempfile.TemporaryDirectory] = []

        self._blink_state = False
        self._blink_timer = QTimer(self)
        self._blink_timer.setInterval(500)
        self._blink_timer.timeout.connect(self._on_blink_tick)

        self._build_ui()
        self._setup_shortcuts()

    def _build_ui(self) -> None:
        container = QWidget()
        root = QVBoxLayout(container)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        self.setCentralWidget(container)

        # 1. Barra superior única y despejada
        header = QWidget()
        header.setObjectName("brandHeader")
        h_lay = QHBoxLayout(header)
        h_lay.setContentsMargins(16, 10, 16, 10)
        h_lay.setSpacing(10)

        logo_lbl = QLabel()
        logo_lbl.setPixmap(
            self._logo_pixmap.scaled(
                30, 30, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        title_lbl = QLabel("KaiProof")
        title_lbl.setObjectName("brandTitle")
        brand_tag = QLabel("jhonX-tech")
        brand_tag.setObjectName("brandTag")

        h_lay.addWidget(logo_lbl)
        h_lay.addWidget(title_lbl)
        h_lay.addWidget(brand_tag)
        h_lay.addSpacing(18)

        # 4 acciones principales claras (sin abrumar)
        self.btn_load_orig = QPushButton("Abrir")
        self.btn_load_orig.setIcon(make_icon("open", "#09090b"))
        self.btn_load_orig.setProperty("accent", "primary")
        self.btn_load_orig.setToolTip("Abrir imagen o documento: PNG, JPG, PDF, PSD o AI (Ctrl+O)")
        self.btn_load_orig.clicked.connect(self._on_load_orig)
        h_lay.addWidget(self.btn_load_orig)

        self.btn_edit_text = QPushButton("Editar texto")
        self.btn_edit_text.setIcon(make_icon("edit", ORANGE))
        self.btn_edit_text.setEnabled(False)
        self.btn_edit_text.setToolTip("Editar precios y textos en vivo con OCR y fuentes (Ctrl+E)")
        self.btn_edit_text.clicked.connect(self._on_open_text_editor)
        h_lay.addWidget(self.btn_edit_text)

        self.btn_load_corr = QPushButton("Comparar")
        self.btn_load_corr.setIcon(make_icon("diff"))
        self.btn_load_corr.setEnabled(False)
        self.btn_load_corr.setToolTip("Cargar versión corregida (PNG, JPG, PDF, PSD o AI) para auditar")
        self.btn_load_corr.clicked.connect(self._on_load_corr)
        h_lay.addWidget(self.btn_load_corr)

        # Menú unificado "Guardar como ▾" con PNG, JPG, PDF, PSD, AI, .kaiproof e Informe HTML
        self.btn_save_menu = QToolButton()
        self.btn_save_menu.setText("Guardar como")
        self.btn_save_menu.setIcon(make_icon("save"))
        self.btn_save_menu.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_save_menu.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_save_menu.setEnabled(False)
        self.btn_save_menu.setStyleSheet(
            f"QToolButton {{ background: {BG_CARD}; border: 1px solid #3a3a45; border-radius: 6px; padding: 5px 11px; font-weight: 600; font-size: 12px; }}"
            f"QToolButton:hover {{ border-color: {ORANGE}; }}"
            f"QToolButton:disabled {{ color: #71717a; border-color: {BORDER_SUBTLE}; }}"
        )
        self._save_menu = QMenu(self)
        save_menu = self._save_menu
        for fmt_label, ext in (
            ("menu_save_png", ".png"),
            ("menu_save_jpg", ".jpg"),
            ("menu_save_pdf", ".pdf"),
            ("menu_save_psd", ".psd"),
            ("menu_save_ai", ".ai"),
        ):
            act = QAction(tr(self._lang, fmt_label), self)
            act.setData(fmt_label)
            act.triggered.connect(lambda _checked=False, e=ext: self._on_export_image(e))
            save_menu.addAction(act)
            self._save_fmt_actions = getattr(self, "_save_fmt_actions", [])
            self._save_fmt_actions.append(act)
        save_menu.addSeparator()
        self.act_save_proj = QAction("Proyecto KaiProof (.kaiproof)", self)
        self.act_save_proj.setEnabled(False)
        self.act_save_proj.triggered.connect(self._on_save_project)
        save_menu.addAction(self.act_save_proj)
        self.act_export_report = QAction("Informe de auditoría (HTML + PNG)", self)
        self.act_export_report.setEnabled(False)
        self.act_export_report.triggered.connect(self._on_export_report)
        save_menu.addAction(self.act_export_report)
        self.btn_save_menu.setMenu(save_menu)
        h_lay.addWidget(self.btn_save_menu)

        h_lay.addStretch()

        self.btn_draw_zone = QPushButton("Zonas")
        self.btn_draw_zone.setIcon(make_icon("zone"))
        self.btn_draw_zone.setCheckable(True)
        self.btn_draw_zone.setEnabled(False)
        self.btn_draw_zone.setToolTip("Dibujar rectángulos autorizados sobre la imagen original")
        self.btn_draw_zone.toggled.connect(self._on_toggle_draw)
        h_lay.addWidget(self.btn_draw_zone)

        self.btn_toggle_panel = QPushButton("Auditoría")
        self.btn_toggle_panel.setCheckable(True)
        self.btn_toggle_panel.setChecked(False)
        self.btn_toggle_panel.setToolTip("Mostrar u ocultar el panel de auditoría")
        self.btn_toggle_panel.toggled.connect(self._on_toggle_side_panel)
        h_lay.addWidget(self.btn_toggle_panel)

        self.btn_theme = QPushButton("Claro" if self._theme_mode == "dark" else "Oscuro")
        self.btn_theme.setToolTip("Cambiar entre tema oscuro y claro")
        self.btn_theme.clicked.connect(self._on_toggle_theme)
        h_lay.addWidget(self.btn_theme)

        self.combo_lang = QComboBox()
        self.combo_lang.setFixedWidth(64)
        for code, short in SUPPORTED_LANGS:
            self.combo_lang.addItem(short, userData=code)
        lang_idx = next((i for i, (c, _) in enumerate(SUPPORTED_LANGS) if c == self._lang), 0)
        self.combo_lang.setCurrentIndex(lang_idx)
        self.combo_lang.currentIndexChanged.connect(self._on_language_changed)
        h_lay.addWidget(self.combo_lang)

        # Menú "⋯" para opciones avanzadas (evita saturar la barra)
        self.btn_more = QToolButton()
        self.btn_more.setText("⋯")
        self.btn_more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        self.btn_more.setToolTip("Más opciones")
        self._more_menu = QMenu(self)
        more_menu = self._more_menu
        self._act_open_proj = QAction("Abrir proyecto (.kaiproof)", self)
        self._act_open_proj.triggered.connect(self._on_open_project)
        more_menu.addAction(self._act_open_proj)
        self.act_meta = QAction("Comparar metadatos", self)
        self.act_meta.setEnabled(False)
        self.act_meta.triggered.connect(self._on_show_metadata)
        more_menu.addAction(self.act_meta)
        self._act_tol = QAction("Ajustar tolerancia T...", self)
        self._act_tol.triggered.connect(self._on_prompt_tolerance)
        more_menu.addAction(self._act_tol)
        self._act_fit = QAction("Ajustar vista (F)", self)
        self._act_fit.triggered.connect(self._on_fit_all)
        more_menu.addAction(self._act_fit)
        more_menu.addSeparator()
        self._act_about = QAction("Acerca de KaiProof...", self)
        self._act_about.triggered.connect(self._on_show_about)
        more_menu.addAction(self._act_about)
        self.btn_more.setMenu(more_menu)
        h_lay.addWidget(self.btn_more)

        root.addWidget(header)

        # 2. Área principal (Bienvenida / Espacio de trabajo)
        self.main_stack = QStackedWidget()
        root.addWidget(self.main_stack, stretch=1)

        # Página 0: Pantalla de bienvenida minimalista con el logo oficial
        welcome = QWidget()
        w_lay = QVBoxLayout(welcome)
        w_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hero_card = QFrame()
        hero_card.setObjectName("heroCard")
        self._hero_card = hero_card
        hero_card.setFixedWidth(520)
        hc_lay = QVBoxLayout(hero_card)
        hc_lay.setContentsMargins(40, 38, 40, 34)
        hc_lay.setSpacing(14)
        hc_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hero_logo = QLabel()
        hero_logo.setPixmap(
            self._logo_pixmap.scaled(
                104, 104, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )
        hero_logo.setAlignment(Qt.AlignmentFlag.AlignCenter)

        hero_title = QLabel(f"KaiProof v{APP_VERSION}")
        self._hero_title = hero_title
        hero_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_title.setStyleSheet("font-size: 26px; font-weight: 800; color: #fafafa;")

        self._hero_sub = QLabel("Edita textos y precios en vivo o audita cambios píxel a píxel.")
        hero_sub = self._hero_sub
        hero_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_sub.setStyleSheet(f"font-size: 13px; color: {TEXT_SECONDARY};")

        fmts_row = QHBoxLayout()
        fmts_row.setSpacing(6)
        fmts_row.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._fmt_pills: list[QLabel] = []
        for fmt in ("PNG", "JPG", "PDF", "PSD", "AI"):
            pill = QLabel(fmt)
            pill.setStyleSheet(
                f"background: {BG_INNER}; color: {ORANGE_TEXT}; border: 1px solid #3a3a45;"
                " border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
            )
            self._fmt_pills.append(pill)
            fmts_row.addWidget(pill)

        self._btn_hero_open = QPushButton("Abrir archivo")
        btn_hero_open = self._btn_hero_open
        btn_hero_open.setProperty("accent", "primary")
        btn_hero_open.setIcon(make_icon("open", "#09090b"))
        btn_hero_open.setFixedHeight(40)
        btn_hero_open.setFixedWidth(210)
        btn_hero_open.clicked.connect(self._on_load_orig)

        self._hero_hint = QLabel("También puedes arrastrar y soltar un archivo en esta ventana")
        hero_hint = self._hero_hint
        hero_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hero_hint.setStyleSheet("font-size: 11px; color: #71717a;")

        hc_lay.addWidget(hero_logo)
        hc_lay.addWidget(hero_title)
        hc_lay.addWidget(hero_sub)
        hc_lay.addLayout(fmts_row)
        hc_lay.addSpacing(8)
        hc_lay.addWidget(btn_hero_open, alignment=Qt.AlignmentFlag.AlignCenter)
        hc_lay.addWidget(hero_hint)
        w_lay.addWidget(hero_card)
        self.main_stack.addWidget(welcome)

        # Página 1: Espacio de trabajo limpio
        workspace = QWidget()
        ws_lay = QVBoxLayout(workspace)
        ws_lay.setContentsMargins(0, 0, 0, 0)
        ws_lay.setSpacing(0)

        # Barra sutil de estado y vista (solo visible cuando hay imagen cargada)
        sub_bar = QWidget()
        self._sub_bar = sub_bar
        sb_lay = QHBoxLayout(sub_bar)
        sb_lay.setContentsMargins(14, 6, 14, 6)
        sb_lay.setSpacing(10)

        self.lbl_status = QLabel("Estado: Sin cargar")
        self.lbl_status.setStyleSheet("font-weight: 700; font-size: 12px;")
        self.lbl_file_info = QLabel("")
        self.lbl_file_info.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px;")

        sb_lay.addWidget(self.lbl_status)
        sb_lay.addWidget(self.lbl_file_info)
        sb_lay.addStretch()

        self.combo_view = QComboBox()
        self.combo_view.addItems(["Paralela", "Superposición", "Mapa", "Parpadeo"])
        self.combo_view.currentIndexChanged.connect(self._on_view_mode_changed)
        self.slider_opacity = QSlider(Qt.Orientation.Horizontal)
        self.slider_opacity.setRange(0, 100)
        self.slider_opacity.setValue(50)
        self.slider_opacity.setFixedWidth(90)
        self.slider_opacity.setVisible(False)
        self.slider_opacity.valueChanged.connect(self._update_overlay_image)

        self.spin_tol = QSpinBox()
        self.spin_tol.setRange(0, 255)
        self.spin_tol.setValue(0)
        self.spin_tol.setFixedWidth(60)
        self.spin_tol.setToolTip("Tolerancia T (0 = exacto)")
        self.spin_tol.valueChanged.connect(self._on_tolerance_changed)

        self.btn_cancel = QPushButton("Cancelar")
        self.btn_cancel.setProperty("accent", "danger")
        self.btn_cancel.setVisible(False)
        self.btn_cancel.clicked.connect(self._on_cancel_compare)

        self._btn_fit_sub = QPushButton("Ajustar")
        btn_fit = self._btn_fit_sub
        btn_fit.setIcon(make_icon("fit"))
        btn_fit.clicked.connect(self._on_fit_all)

        sb_lay.addWidget(self.btn_cancel)
        sb_lay.addWidget(QLabel("T:"))
        sb_lay.addWidget(self.spin_tol)
        sb_lay.addWidget(self.combo_view)
        sb_lay.addWidget(self.slider_opacity)
        sb_lay.addWidget(btn_fit)
        ws_lay.addWidget(sub_bar)

        # Visores + panel lateral plegable
        splitter = QSplitter(Qt.Orientation.Horizontal, self)
        ws_lay.addWidget(splitter, stretch=1)

        self.view_stack = QStackedWidget()
        splitter.addWidget(self.view_stack)

        # Página 0 de view_stack: Paralela (Original | Corregida | Mapa)
        parallel_widget = QWidget()
        p_layout = QHBoxLayout(parallel_widget)
        p_layout.setContentsMargins(8, 8, 6, 8)
        p_layout.setSpacing(6)

        self.view_orig = ImageViewport(allow_zone_drawing=True)
        self.view_corr = ImageViewport(allow_zone_drawing=False)
        self.view_map = ImageViewport(allow_zone_drawing=False)

        self._parallel_hdrs: list[tuple[QLabel, str]] = []
        for key, vp in (
            ("lbl_original", self.view_orig),
            ("lbl_corrected", self.view_corr),
            ("lbl_diff_map", self.view_map),
        ):
            col = QVBoxLayout()
            col.setSpacing(3)
            hdr = QLabel(tr(self._lang, key))
            hdr.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px; font-weight: 700; padding-left: 2px;")
            self._parallel_hdrs.append((hdr, key))
            col.addWidget(hdr)
            col.addWidget(vp, stretch=1)
            p_layout.addLayout(col, stretch=1)

        self.view_stack.addWidget(parallel_widget)

        # Página 1 de view_stack: Vista única (solo original / Superposición / Mapa / Parpadeo)
        single_wrap = QWidget()
        sw_lay = QVBoxLayout(single_wrap)
        sw_lay.setContentsMargins(8, 8, 6, 8)
        self.view_single = ImageViewport(allow_zone_drawing=True)
        sw_lay.addWidget(self.view_single)
        self.view_stack.addWidget(single_wrap)

        self._views = [self.view_orig, self.view_corr, self.view_map, self.view_single]
        for v in self._views:
            v.zoom_changed.connect(self._sync_zoom_from)
            v.scroll_changed.connect(self._sync_scroll_from)
        self.view_orig.zone_drawn.connect(self._on_zone_drawn)
        self.view_single.zone_drawn.connect(self._on_zone_drawn)

        # Panel lateral plegable (simplificado)
        self.side_panel = QWidget()
        self.side_panel.setMinimumWidth(310)
        self.side_panel.setMaximumWidth(390)
        s_layout = QVBoxLayout(self.side_panel)
        s_layout.setContentsMargins(4, 8, 8, 8)
        s_layout.setSpacing(8)

        self._box_status = QGroupBox("Resumen")
        box_status = self._box_status
        st_layout = QVBoxLayout(box_status)
        self.lbl_counts = QLabel("Conteo exacto: —")
        self.lbl_counts.setWordWrap(True)
        self.lbl_counts.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
        self.lbl_warnings = QLabel("")
        self.lbl_warnings.setWordWrap(True)
        self.lbl_warnings.setStyleSheet(f"color: {YELLOW_TOL}; font-size: 11px;")
        st_layout.addWidget(self.lbl_counts)
        st_layout.addWidget(self.lbl_warnings)
        s_layout.addWidget(box_status)

        self._box_zones = QGroupBox("Zonas autorizadas")
        box_zones = self._box_zones
        z_layout = QVBoxLayout(box_zones)
        self.lbl_auth_pct = QLabel("Área autorizada: 0.00 %")
        self.lbl_auth_pct.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 12px;")
        self.list_zones = QListWidget()
        z_btns = QHBoxLayout()
        self.btn_del_zone = QPushButton("Eliminar")
        self.btn_del_zone.setIcon(make_icon("trash"))
        self.btn_del_zone.clicked.connect(self._on_delete_zone)
        self.btn_clear_zones = QPushButton("Limpiar")
        self.btn_clear_zones.clicked.connect(self._on_clear_zones)
        z_btns.addWidget(self.btn_del_zone)
        z_btns.addWidget(self.btn_clear_zones)
        z_layout.addWidget(self.lbl_auth_pct)
        z_layout.addWidget(self.list_zones)
        z_layout.addLayout(z_btns)
        s_layout.addWidget(box_zones)

        self._box_regions = QGroupBox("Regiones")
        box_regions = self._box_regions
        r_layout = QVBoxLayout(box_regions)
        self.list_regions = QListWidget()
        self.list_regions.currentRowChanged.connect(self._on_region_selected)
        r_btns = QHBoxLayout()
        self.combo_rev_state = QComboBox()
        self.combo_rev_state.addItems(
            [ReviewState.PENDIENTE.value, ReviewState.REVISADA.value, ReviewState.CORREGIR.value]
        )
        self.btn_apply_rev = QPushButton("Aplicar")
        self.btn_apply_rev.clicked.connect(self._on_apply_review_state)
        r_btns.addWidget(self.combo_rev_state)
        r_btns.addWidget(self.btn_apply_rev)
        r_layout.addWidget(self.list_regions)
        r_layout.addLayout(r_btns)
        s_layout.addWidget(box_regions, stretch=1)

        self.side_panel.setVisible(False)
        splitter.addWidget(self.side_panel)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)

        self.main_stack.addWidget(workspace)

        # 3. Pie de firma oficial jhonX-tech
        footer = QWidget()
        self._footer = footer
        f_lay = QHBoxLayout(footer)
        f_lay.setContentsMargins(14, 4, 14, 4)
        self.lbl_signature = QLabel(tr(self._lang, "footer_sig"))
        self.lbl_signature.setStyleSheet(f"color: {TEXT_SECONDARY}; font-size: 11px; font-weight: 600;")
        self.btn_about_footer = QPushButton("Acerca de")
        self.btn_about_footer.setStyleSheet("padding: 2px 8px; font-size: 11px;")
        self.btn_about_footer.clicked.connect(self._on_show_about)
        f_lay.addWidget(self.lbl_signature)
        f_lay.addStretch()
        f_lay.addWidget(self.btn_about_footer)
        root.addWidget(footer)

        self._apply_theme(self._theme_mode)
        self._apply_language(self._lang)

    def _setup_shortcuts(self) -> None:
        QShortcut(QKeySequence("Ctrl+O"), self, self._on_load_orig)
        QShortcut(QKeySequence("Ctrl+E"), self, self._on_open_text_editor)
        QShortcut(QKeySequence("Ctrl+S"), self, self._on_save_project)
        QShortcut(QKeySequence("F"), self, self._on_fit_all)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                if Path(url.toLocalFile()).suffix.lower() in SUPPORTED_OPEN_EXTENSIONS:
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.suffix.lower() in SUPPORTED_OPEN_EXTENSIONS:
                if self._orig_rgba is None:
                    self._load_original_file(p)
                else:
                    self._load_corrected_file(p)
                break

    def _on_language_changed(self) -> None:
        code = self.combo_lang.currentData()
        if code in ("es", "en", "ja"):
            self._lang = code
            self._settings.setValue("lang", code)
            self._apply_language(code)

    def _apply_language(self, lang: str) -> None:
        t = lambda k, **kw: tr(lang, k, **kw)
        self.btn_load_orig.setText(t("btn_open"))
        self.btn_edit_text.setText(t("btn_edit_text"))
        self.btn_load_corr.setText(t("btn_compare"))
        self.btn_save_menu.setText(t("btn_save_as"))
        self.btn_draw_zone.setText(t("btn_zones"))
        self.btn_toggle_panel.setText(t("btn_audit"))
        self.btn_theme.setText(t("btn_theme_dark") if self._theme_mode == "light" else t("btn_theme_light"))
        self._btn_fit_sub.setText(t("btn_fit"))
        self.btn_cancel.setText(t("btn_cancel"))
        self.btn_del_zone.setText(t("btn_delete"))
        self.btn_clear_zones.setText(t("btn_clear"))
        self.btn_apply_rev.setText(t("btn_apply"))
        self.btn_about_footer.setText(t("btn_about"))
        self._btn_hero_open.setText(t("btn_open_file"))
        self._hero_sub.setText(t("welcome_sub"))
        self._hero_hint.setText(t("welcome_hint"))
        self.lbl_signature.setText(t("footer_sig"))
        self._box_status.setTitle(t("box_summary"))
        self._box_zones.setTitle(t("box_zones"))
        self._box_regions.setTitle(t("box_regions"))
        for act in getattr(self, "_save_fmt_actions", []):
            act.setText(t(act.data()))
        self.act_save_proj.setText(t("menu_save_proj"))
        self.act_export_report.setText(t("menu_export_report"))
        self._act_open_proj.setText(t("menu_open_proj"))
        self.act_meta.setText(t("menu_meta"))
        self._act_tol.setText(t("menu_tol"))
        self._act_fit.setText(t("menu_fit"))
        self._act_about.setText(t("menu_about"))
        for hdr, key in self._parallel_hdrs:
            hdr.setText(t(key))
        cur_view = self.combo_view.currentIndex()
        self.combo_view.blockSignals(True)
        self.combo_view.clear()
        self.combo_view.addItems([t("view_parallel"), t("view_overlay"), t("view_map"), t("view_blink")])
        self.combo_view.setCurrentIndex(max(0, cur_view))
        self.combo_view.blockSignals(False)
        if self._diff_result is not None:
            self.lbl_status.setText(t("status_prefix", status=self._diff_result.status.value))
        elif self._orig_rgba is not None:
            self.lbl_status.setText(t("status_loaded"))
        else:
            self.lbl_status.setText(t("status_none"))

    def _on_toggle_theme(self) -> None:
        new_mode = "light" if self._theme_mode == "dark" else "dark"
        self._theme_mode = new_mode
        self._settings.setValue("theme", new_mode)
        self._apply_theme(new_mode)

    def _apply_theme(self, mode: str) -> None:
        ss = get_stylesheet(mode)
        self.setStyleSheet(ss)
        self._save_menu.setStyleSheet(ss)
        self._more_menu.setStyleSheet(ss)
        is_light = mode == "light"
        card_bg = "#ffffff" if is_light else BG_CARD
        rail_bg = "#ffffff" if is_light else BG_RAIL
        border_sub = "#e4e4e7" if is_light else BORDER_SUBTLE
        border_str = "#cbd5e1" if is_light else "#3a3a45"
        txt_pri = "#09090b" if is_light else "#fafafa"

        self.btn_theme.setText(
            tr(self._lang, "btn_theme_dark") if is_light else tr(self._lang, "btn_theme_light")
        )
        tb_css = (
            f"QToolButton {{ background: {card_bg}; color: {txt_pri}; border: 1px solid {border_str}; "
            f"border-radius: 6px; padding: 5px 11px; font-weight: 600; font-size: 12px; }}"
            f"QToolButton:hover {{ border-color: {ORANGE}; }}"
            f"QToolButton:disabled {{ color: #94a3b8; border-color: {border_sub}; }}"
        )
        self.btn_save_menu.setStyleSheet(tb_css)
        self.btn_more.setStyleSheet(tb_css)
        self._hero_card.setStyleSheet(
            f"#heroCard {{ background: {card_bg}; border: 1px solid {border_sub}; border-radius: 16px; }}"
        )
        self._hero_title.setStyleSheet(f"font-size: 26px; font-weight: 800; color: {txt_pri};")
        self._sub_bar.setStyleSheet(f"background: {rail_bg}; border-bottom: 1px solid {border_sub};")
        self._footer.setStyleSheet(f"background: {rail_bg}; border-top: 1px solid {border_sub};")
        pill_bg = "#fff7ed" if is_light else BG_INNER
        pill_fg = "#c2410c" if is_light else ORANGE_TEXT
        pill_bd = "#fdba74" if is_light else "#3a3a45"
        for pill in getattr(self, "_fmt_pills", []):
            pill.setStyleSheet(
                f"background: {pill_bg}; color: {pill_fg}; border: 1px solid {pill_bd};"
                " border-radius: 5px; padding: 3px 9px; font-size: 11px; font-weight: 700;"
            )
        warn_color = "#a16207" if is_light else YELLOW_TOL
        self.lbl_warnings.setStyleSheet(f"color: {warn_color}; font-size: 11px;")
        if self._diff_result is not None:
            self.lbl_status.setStyleSheet(
                f"color: {self._status_color(self._diff_result.status)}; font-weight: 800; font-size: 12px;"
            )
        elif self._orig_rgba is not None:
            st_fg = "#c2410c" if is_light else ORANGE_TEXT
            self.lbl_status.setStyleSheet(f"color: {st_fg}; font-weight: 700; font-size: 12px;")

    def _status_color(self, status: AuditStatus) -> str:
        if self._theme_mode == "light":
            return {
                AuditStatus.NO_CONCLUYENTE: "#a16207",
                AuditStatus.DIFERENCIAS_FUERA_DE_ZONA: "#b91c1c",
                AuditStatus.CAMBIOS_TENUES_FUERA_DE_ZONA: "#a16207",
                AuditStatus.SOLO_DIFERENCIAS_DENTRO_DE_ZONA: "#15803d",
                AuditStatus.DIFERENCIAS_BAJO_TOLERANCIA: "#a16207",
                AuditStatus.SIN_DIFERENCIAS: "#0369a1",
            }.get(status, "#c2410c")
        return _STATUS_COLOR.get(status, ORANGE_TEXT)

    def _on_show_about(self) -> None:
        notices = resolve_asset_path("THIRD_PARTY_NOTICES.txt")
        dlg = AboutDialog(self._logo_pixmap, notices_path=notices, lang=self._lang, parent=self)
        dlg.setStyleSheet(get_stylesheet(self._theme_mode))
        dlg.exec()

    def _on_toggle_side_panel(self, checked: bool) -> None:
        self.side_panel.setVisible(checked)

    def _on_prompt_tolerance(self) -> None:
        val, ok = QInputDialog.getInt(
            self, "Tolerancia T", "Diferencia máxima de canal (0 = exacto):", self.spin_tol.value(), 0, 255
        )
        if ok:
            self.spin_tol.setValue(val)

    def _on_fit_all(self) -> None:
        for v in self._views:
            if not v.sceneRect().isEmpty():
                v.fitInView(v.sceneRect(), Qt.AspectRatioMode.KeepAspectRatio)

    def _sync_zoom_from(self, factor: float) -> None:
        sender = self.sender()
        for v in self._views:
            if v is not sender:
                v.sync_zoom(factor)

    def _sync_scroll_from(self, h_val: int, v_val: int) -> None:
        sender = self.sender()
        for v in self._views:
            if v is not sender:
                v.sync_scroll(h_val, v_val)

    def _on_toggle_draw(self, checked: bool) -> None:
        self.view_orig.set_draw_mode(checked)
        self.view_single.set_draw_mode(checked)

    def _on_load_orig(self) -> None:
        file_path, _ = QFileDialog.getOpenFileName(self, "Abrir archivo", "", OPEN_FILE_FILTER)
        if not file_path:
            return
        self._load_original_file(Path(file_path))

    def _load_original_file(self, path: Path) -> bool:
        try:
            arr, meta = load_image_any_format(path, check_ram=True)
        except (PngValidationError, InsufficientMemoryError, FormatIOError) as exc:
            QMessageBox.critical(self, "Error al abrir archivo", str(exc))
            return False

        self._blink_timer.stop()
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None
        self.btn_cancel.setVisible(False)

        self._orig_path = path
        self._orig_meta = meta
        self._orig_rgba = arr
        self._corr_path = None
        self._corr_meta = None
        self._corr_rgba = None
        self._meta_cmp = None
        self._diff_result = None
        self._diff_rgba = None
        self._zones.clear()
        self._previous_zone_mask = None
        self._pending_region_states.clear()
        self._prev_region_box_states.clear()

        self.view_orig.set_image(arr)
        self.view_orig.set_zones([])
        self.view_corr.set_image(None)
        self.view_map.set_image(None)
        self.view_single.set_image(arr)
        self.view_single.set_zones([])
        for v in self._views:
            v.highlight_region(None)
        self.btn_draw_zone.setChecked(False)
        self.btn_toggle_panel.setChecked(False)

        # Mostrar un único lienzo limpio mientras solo hay 1 imagen
        self.main_stack.setCurrentIndex(1)
        self.view_stack.setCurrentIndex(1)
        self._on_fit_all()

        self.btn_draw_zone.setEnabled(True)
        self.btn_load_corr.setEnabled(True)
        self.btn_edit_text.setEnabled(True)
        self.btn_save_menu.setEnabled(True)
        self.act_meta.setEnabled(False)
        self.act_save_proj.setEnabled(False)
        self.act_export_report.setEnabled(False)

        self._refresh_zones_ui()
        self.list_regions.clear()
        self.lbl_status.setText(tr(self._lang, "status_loaded"))
        st_fg = "#c2410c" if self._theme_mode == "light" else ORANGE_TEXT
        self.lbl_status.setStyleSheet(f"color: {st_fg}; font-weight: 700; font-size: 12px;")
        self.lbl_file_info.setText(f"{path.name}  •  {meta.width}×{meta.height} px")
        self.lbl_counts.setText(f"Dimensiones: {meta.width}×{meta.height} px")
        self.lbl_warnings.setText(
            "Conversiones: " + (", ".join(meta.conversions) if meta.conversions else "Ninguna")
        )
        return True

    def _on_open_text_editor(self) -> None:
        if self._orig_rgba is None or self._orig_path is None:
            return
        dlg = TextEditorDialog(self._corr_rgba if self._corr_rgba is not None else self._orig_rgba, lang=self._lang, parent=self)
        dlg.setStyleSheet(get_stylesheet(self._theme_mode))
        if dlg.exec() and dlg.result_rgba is not None:
            tdir = tempfile.TemporaryDirectory(prefix="kaiproof_edit_")
            self._temp_dirs.append(tdir)
            edited_path = Path(tdir.name) / f"{self._orig_path.stem}_editado.png"
            save_png_preserving_metadata(
                dlg.result_rgba,
                edited_path,
                source_path=self._orig_path,
                source_meta=self._orig_meta,
            )
            new_zones = [z for z in dlg.edited_zones if z not in self._zones]
            if new_zones:
                if self._corr_rgba is not None and self._orig_meta is not None:
                    self._previous_zone_mask = build_zone_mask(
                        self._zones, self._orig_meta.width, self._orig_meta.height
                    )
                self._zones.extend(new_zones)
                self._refresh_zones_ui()
            self._load_corrected_file(edited_path)

    def _on_load_corr(self) -> None:
        if self._orig_meta is None:
            return
        file_path, _ = QFileDialog.getOpenFileName(self, "Comparar con archivo", "", OPEN_FILE_FILTER)
        if not file_path:
            return
        self._load_corrected_file(Path(file_path))

    def _load_corrected_file(self, path: Path) -> None:
        assert self._orig_meta is not None
        try:
            arr, meta = load_image_any_format(path, check_ram=True)
            if (meta.width, meta.height) != (self._orig_meta.width, self._orig_meta.height):
                raise PngValidationError(
                    f"Las dimensiones no coinciden: original {self._orig_meta.width}×{self._orig_meta.height} "
                    f"vs corregida {meta.width}×{meta.height}."
                )
        except (PngValidationError, InsufficientMemoryError, FormatIOError) as exc:
            QMessageBox.critical(self, "Error al cargar corregida", str(exc))
            return

        self._corr_path = path
        self._corr_meta = meta
        self._corr_rgba = arr
        self._meta_cmp = compare_metadata(self._orig_meta, meta)
        self.view_corr.set_image(arr)
        self.view_corr.set_zones(self._zones)
        self.view_stack.setCurrentIndex(0)
        self.combo_view.setCurrentIndex(0)
        self.btn_toggle_panel.setChecked(True)
        self._on_fit_all()
        self.act_meta.setEnabled(True)

        if self._meta_cmp.inconclusive:
            QMessageBox.warning(
                self,
                "Discrepancia de metadatos",
                "Se detectaron diferencias de metadatos (estado No concluyente):\n\n• "
                + "\n• ".join(self._meta_cmp.warnings),
            )

        self._run_comparison()

    def _on_export_image(self, ext: str) -> None:
        # Exporta la versión corregida si existe; si no, la original
        rgba = self._corr_rgba if self._corr_rgba is not None else self._orig_rgba
        if rgba is None:
            return
        default_stem = self._orig_path.stem if self._orig_path else "kaiproof_salida"
        suffix_tag = "_editado" if self._corr_rgba is not None else "_copia"
        suggested = f"{default_stem}{suffix_tag}{ext}"
        out_path, _ = QFileDialog.getSaveFileName(
            self, f"Guardar como {ext.upper()}", suggested, f"Archivo (*{ext})"
        )
        if not out_path:
            return
        target = Path(out_path)
        if not target.suffix:
            target = target.with_suffix(ext)
        try:
            saved = save_image_any_format(
                rgba,
                target,
                protected_paths=[p for p in (self._orig_path, self._corr_path) if p is not None],
            )
            extra = ""
            if ext in (".psd", ".ai", ".pdf"):
                extra = "\n(Exportación compuesta rasterizada; sin capas/vectores editables.)"
            QMessageBox.information(self, "Archivo guardado", f"Guardado en:\n{saved}{extra}")
        except Exception as exc:
            QMessageBox.critical(self, "Error al guardar", str(exc))

    def _snapshot_review_states(self) -> None:
        if self._diff_result is None:
            return
        for reg in self._diff_result.regions:
            if reg.review_state != ReviewState.PENDIENTE:
                self._prev_region_box_states[(reg.category, reg.x0, reg.y0, reg.x1, reg.y1)] = reg.review_state

    def _on_zone_drawn(self, rect: ZoneRect) -> None:
        if self._orig_meta is None:
            return
        if self._corr_rgba is not None:
            self._previous_zone_mask = build_zone_mask(
                self._zones, self._orig_meta.width, self._orig_meta.height
            )
            self._snapshot_review_states()
        self._zones.append(rect)
        self._refresh_zones_ui()
        if self._corr_rgba is not None:
            self._run_comparison()

    def _on_delete_zone(self) -> None:
        row = self.list_zones.currentRow()
        if row < 0 or row >= len(self._zones):
            return
        if self._orig_meta is not None and self._corr_rgba is not None:
            self._previous_zone_mask = build_zone_mask(
                self._zones, self._orig_meta.width, self._orig_meta.height
            )
            self._snapshot_review_states()
        self._zones.pop(row)
        self._refresh_zones_ui()
        if self._corr_rgba is not None:
            self._run_comparison()

    def _on_clear_zones(self) -> None:
        if not self._zones:
            return
        if self._orig_meta is not None and self._corr_rgba is not None:
            self._previous_zone_mask = build_zone_mask(
                self._zones, self._orig_meta.width, self._orig_meta.height
            )
            self._snapshot_review_states()
        self._zones.clear()
        self._refresh_zones_ui()
        if self._corr_rgba is not None:
            self._run_comparison()

    def _refresh_zones_ui(self) -> None:
        self.list_zones.clear()
        for idx, z in enumerate(self._zones):
            lbl = f" ({z.label})" if z.label else ""
            self.list_zones.addItem(f"Z{idx + 1}{lbl}: [{z.x0}, {z.x1}) × [{z.y0}, {z.y1})")
        self.view_orig.set_zones(self._zones)
        self.view_corr.set_zones(self._zones)
        self.view_map.set_zones(self._zones)
        self.view_single.set_zones(self._zones)

        if self._orig_meta is not None:
            mask = build_zone_mask(self._zones, self._orig_meta.width, self._orig_meta.height)
            pct = (int(np.count_nonzero(mask)) / mask.size) * 100.0
            self.lbl_auth_pct.setText(f"Área autorizada: {pct:.2f} %")

    def _on_tolerance_changed(self) -> None:
        if self._corr_rgba is not None:
            self._snapshot_review_states()
            self._run_comparison()

    def _run_comparison(self) -> None:
        if self._orig_rgba is None or self._corr_rgba is None:
            return
        if self._worker is not None:
            self._worker.cancel()

        self._discard_result()
        self._compare_gen += 1
        self.btn_cancel.setVisible(True)
        self.lbl_status.setText(tr(self._lang, "status_calc"))

        thread, worker = start_compare_thread(
            orig_rgba=self._orig_rgba,
            corr_rgba=self._corr_rgba,
            zones=self._zones,
            tolerance=self.spin_tol.value(),
            metadata_comparison=self._meta_cmp,
            previous_zone_mask=self._previous_zone_mask,
        )
        self._active_threads.append((thread, worker))
        self._worker_thread = thread
        self._worker = worker

        def _cleanup() -> None:
            self._active_threads = [pair for pair in self._active_threads if pair[0] is not thread]
            worker.deleteLater()
            thread.deleteLater()

        worker.finished.connect(self._on_compare_finished, Qt.ConnectionType.QueuedConnection)
        worker.failed.connect(self._on_compare_failed, Qt.ConnectionType.QueuedConnection)
        thread.finished.connect(_cleanup, Qt.ConnectionType.QueuedConnection)
        thread.start()

    def _discard_result(self) -> None:
        self._diff_result = None
        self._diff_rgba = None
        self.view_map.set_image(None)
        self.list_regions.clear()
        self.act_save_proj.setEnabled(False)
        self.act_export_report.setEnabled(False)

    def _on_cancel_compare(self) -> None:
        if self._worker is not None:
            self._worker.cancel()
            self._worker = None
        self.btn_cancel.setVisible(False)
        self.lbl_status.setText(tr(self._lang, "status_cancelled"))

    def _on_compare_failed(self, msg: str) -> None:
        if self.sender() is not None and self.sender() is not self._worker:
            return
        self.btn_cancel.setVisible(False)
        QMessageBox.critical(self, "Error de comparación", msg)

    def _on_compare_finished(self, result: DiffResult) -> None:
        if self.sender() is not None and self.sender() is not self._worker:
            return
        self.btn_cancel.setVisible(False)
        if result.cancelled:
            self.lbl_status.setText(tr(self._lang, "status_cancelled"))
            return

        self._diff_result = result
        if self._pending_region_states:
            for reg in self._diff_result.regions:
                if reg.region_id in self._pending_region_states:
                    reg.review_state = self._pending_region_states[reg.region_id]
            self._pending_region_states.clear()
        elif self._prev_region_box_states:
            for reg in self._diff_result.regions:
                key = (reg.category, reg.x0, reg.y0, reg.x1, reg.y1)
                if key in self._prev_region_box_states:
                    reg.review_state = self._prev_region_box_states[key]

        self._diff_rgba = render_category_map_rgba(result.category_map, base_rgba=self._orig_rgba)
        self.view_map.set_image(self._diff_rgba)
        self.view_map.set_zones(self._zones)
        self._on_fit_all()

        color = self._status_color(result.status)
        self.lbl_status.setText(tr(self._lang, "status_prefix", status=result.status.value))
        self.lbl_status.setStyleSheet(f"color: {color}; font-weight: 800; font-size: 12px;")

        self.lbl_counts.setText(
            f"Conteo exacto: {result.exact_diff_count:,} px  |  RGB oculto (α=0): {result.invisible_rgb_diff_count:,} px\n"
            f"Fuera >T: {result.category_counts[PixelCategory.OUT_ZONE_GT_T]:,} | "
            f"Fuera 1..T: {result.category_counts[PixelCategory.OUT_ZONE_LE_T]:,}\n"
            f"Dentro >T: {result.category_counts[PixelCategory.IN_ZONE_GT_T]:,} | "
            f"Dentro 1..T: {result.category_counts[PixelCategory.IN_ZONE_LE_T]:,}"
        )
        self.lbl_warnings.setText("• " + "\n• ".join(result.warnings) if result.warnings else "Sin avisos.")
        self.lbl_auth_pct.setText(f"Área autorizada: {result.authorized_pct:.2f} %")

        self._refresh_regions_list()
        self._on_view_mode_changed(self.combo_view.currentIndex())

        self.act_save_proj.setEnabled(True)
        self.act_export_report.setEnabled(True)

    def _refresh_regions_list(self) -> None:
        self.list_regions.clear()
        if self._diff_result is None:
            return
        for r in self._diff_result.regions:
            tag = _CAT_SHORT.get(r.category, str(r.category))
            bloque = " [bloque]" if r.is_merged_block else ""
            self.list_regions.addItem(
                QListWidgetItem(
                    f"#{r.region_id} | {tag} | {r.pixel_count:,} px{bloque} | [{r.review_state.value}]"
                )
            )

    def _on_region_selected(self, row: int) -> None:
        if self._diff_result is None or row < 0 or row >= len(self._diff_result.regions):
            return
        reg = self._diff_result.regions[row]
        for v in self._views:
            v.highlight_region(reg)

    def _on_apply_review_state(self) -> None:
        if self._diff_result is None:
            return
        row = self.list_regions.currentRow()
        if row < 0 or row >= len(self._diff_result.regions):
            return
        new_state = ReviewState(self.combo_rev_state.currentText())
        reg = self._diff_result.regions[row]
        reg.review_state = new_state
        key = (reg.category, reg.x0, reg.y0, reg.x1, reg.y1)
        if new_state == ReviewState.PENDIENTE:
            self._prev_region_box_states.pop(key, None)
        else:
            self._prev_region_box_states[key] = new_state
        self._refresh_regions_list()
        self.list_regions.setCurrentRow(row)

    def _on_view_mode_changed(self, idx: int) -> None:
        self._blink_timer.stop()
        self.slider_opacity.setVisible(idx == 1)
        if self._corr_rgba is None:
            self.view_stack.setCurrentIndex(1)
            return
        if idx == 0:
            self.view_stack.setCurrentIndex(0)
        elif idx == 1:
            self.view_stack.setCurrentIndex(1)
            self._update_overlay_image()
        elif idx == 2:
            self.view_stack.setCurrentIndex(1)
            if self._diff_rgba is not None:
                self.view_single.set_image(self._diff_rgba)
                self.view_single.set_zones(self._zones)
        elif idx == 3:
            self.view_stack.setCurrentIndex(1)
            self._blink_state = False
            self._on_blink_tick()
            self._blink_timer.start()

    def _update_overlay_image(self) -> None:
        if self._orig_rgba is None or self._corr_rgba is None:
            return
        alpha = self.slider_opacity.value() / 100.0
        blended = cv2.addWeighted(self._orig_rgba, 1.0 - alpha, self._corr_rgba, alpha, 0.0)
        self.view_single.set_image(blended)
        self.view_single.set_zones(self._zones)

    def _on_blink_tick(self) -> None:
        self._blink_state = not self._blink_state
        img = self._corr_rgba if self._blink_state else self._orig_rgba
        if img is not None:
            self.view_single.set_image(img)
            self.view_single.set_zones(self._zones)

    def _on_show_metadata(self) -> None:
        if self._orig_meta and self._corr_meta and self._meta_cmp:
            dlg = MetadataDialog(self._orig_meta, self._corr_meta, self._meta_cmp, parent=self)
            dlg.setStyleSheet(get_stylesheet(self._theme_mode))
            dlg.exec()

    def _on_save_project(self) -> None:
        if not (self._orig_path and self._corr_path and self._diff_result):
            return
        if self._orig_rgba is None or self._corr_rgba is None:
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Guardar proyecto KaiProof", "auditoria.kaiproof", "Proyectos KaiProof (*.kaiproof)"
        )
        if not out_path:
            return
        if not Path(out_path).suffix:
            out_path += ".kaiproof"
        if Path(out_path).resolve() in {self._orig_path.resolve(), self._corr_path.resolve()}:
            QMessageBox.critical(self, "Error al guardar", "Bloqueado: no se puede sobrescribir un archivo original.")
            return
        try:
            orig_for_zip = self._orig_path
            corr_for_zip = self._corr_path
            # Garantizar que proyectos originados en JPG/PDF/PSD/AI guarden PNG válidos dentro del ZIP
            if orig_for_zip.suffix.lower() != ".png" or corr_for_zip.suffix.lower() != ".png":
                tdir = tempfile.TemporaryDirectory(prefix="kaiproof_save_")
                self._temp_dirs.append(tdir)
                if orig_for_zip.suffix.lower() != ".png":
                    orig_for_zip = Path(tdir.name) / "original.png"
                    Image.fromarray(self._orig_rgba, mode="RGBA").save(orig_for_zip, format="PNG")
                if corr_for_zip.suffix.lower() != ".png":
                    corr_for_zip = Path(tdir.name) / "corrected.png"
                    Image.fromarray(self._corr_rgba, mode="RGBA").save(corr_for_zip, format="PNG")

            save_kaiproof(
                target_path=out_path,
                orig_path=orig_for_zip,
                corr_path=corr_for_zip,
                zones=self._zones,
                tolerance=self.spin_tol.value(),
                diff_result=self._diff_result,
                sources={"original": self._orig_meta.sha256, "corrected": self._corr_meta.sha256},
                protected_paths=[p for p in (self._orig_path, self._corr_path) if p is not None],
            )
            QMessageBox.information(self, "Proyecto guardado", f"Guardado en:\n{out_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Error al guardar", str(exc))

    def _on_open_project(self) -> None:
        in_path, _ = QFileDialog.getOpenFileName(
            self, "Abrir proyecto KaiProof", "", "Proyectos KaiProof (*.kaiproof)"
        )
        if not in_path:
            return
        try:
            self._blink_timer.stop()
            loaded = load_kaiproof(in_path)
            tdir = tempfile.TemporaryDirectory(prefix="kaiproof_open_")
            self._temp_dirs.append(tdir)
            p_orig = Path(tdir.name) / "original.png"
            p_corr = Path(tdir.name) / "corrected.png"
            p_orig.write_bytes(loaded.original_bytes)
            p_corr.write_bytes(loaded.corrected_bytes)

            if not self._load_original_file(p_orig):
                return
            raw_src = loaded.manifest.get("source_sha256")
            src = raw_src if isinstance(raw_src, dict) else {}
            if isinstance(src.get("original"), str):
                self._orig_meta.sha256 = src["original"]
            self._zones = list(loaded.zones)
            self._pending_region_states = dict(loaded.region_states)
            self.spin_tol.setValue(loaded.tolerance)
            self._refresh_zones_ui()
            self._load_corrected_file(p_corr)
            if self._corr_meta is not None and isinstance(src.get("corrected"), str):
                self._corr_meta.sha256 = src["corrected"]
        except (KaiproofArchiveError, PngValidationError, InsufficientMemoryError, FormatIOError) as exc:
            QMessageBox.critical(self, "Error al abrir .kaiproof", str(exc))

    def _on_export_report(self) -> None:
        if not (self._orig_meta and self._corr_meta and self._meta_cmp and self._diff_result):
            return
        out_path, _ = QFileDialog.getSaveFileName(
            self, "Exportar informe HTML", "informe_kaiproof.html", "Informe HTML (*.html)"
        )
        if not out_path:
            return
        if not Path(out_path).suffix:
            out_path += ".html"
        try:
            html_file, png_file = export_report(
                html_path=out_path,
                orig_meta=self._orig_meta,
                corr_meta=self._corr_meta,
                meta_cmp=self._meta_cmp,
                zones=self._zones,
                diff_result=self._diff_result,
                base_rgba=self._orig_rgba,
                protected_paths=[p for p in (self._orig_path, self._corr_path) if p is not None],
            )
            QMessageBox.information(
                self, "Informe exportado", f"HTML: {html_file}\nPNG del mapa: {png_file}"
            )
        except Exception as exc:
            QMessageBox.critical(self, "Error al exportar informe", str(exc))

    def closeEvent(self, event) -> None:
        self._blink_timer.stop()
        if self._worker is not None:
            self._worker.cancel()
        for thread, worker in list(self._active_threads):
            try:
                worker.cancel()
                thread.quit()
                thread.wait(1500)
            except RuntimeError:
                pass
        for td in self._temp_dirs:
            try:
                td.cleanup()
            except Exception:
                pass
        self._temp_dirs.clear()
        super().closeEvent(event)
