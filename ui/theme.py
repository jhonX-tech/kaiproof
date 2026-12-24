"""Sistema visual y hoja de estilos oscura jhonX-tech para KaiProof v0.2."""

from __future__ import annotations

# Paleta oficial jhonX-tech (negro carbón mate, naranja vibrante, acentos rojo/blanco)
BG_CANVAS = "#09090b"
BG_RAIL = "#101013"
BG_CARD = "#16161a"
BG_INNER = "#0e0e11"
BORDER_SUBTLE = "#27272f"
BORDER_STRONG = "#3a3a45"

ORANGE = "#f97316"
ORANGE_BRIGHT = "#ff7b00"
ORANGE_HOVER = "#ea580c"
ORANGE_TEXT = "#fb923c"
ORANGE_SOFT = "rgba(249, 115, 22, 0.16)"

RED_ACCENT = "#ef233c"
RED_DARK = "#dc2626"
GREEN_ZONE = "#22c55e"
YELLOW_TOL = "#facc15"
CYAN_FOCUS = "#38bdf8"

TEXT_PRIMARY = "#fafafa"
TEXT_SECONDARY = "#a1a1aa"
TEXT_MUTED = "#71717a"

DARK_STYLESHEET = f"""
QWidget {{
    background-color: {BG_CANVAS};
    color: {TEXT_PRIMARY};
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 13px;
}}

QMainWindow, QDialog {{
    background-color: {BG_CANVAS};
}}

/* Barra superior de marca */
#brandHeader {{
    background-color: {BG_RAIL};
    border-bottom: 2px solid {ORANGE};
}}

#brandTitle {{
    font-size: 16px;
    font-weight: 800;
    color: {TEXT_PRIMARY};
    background: transparent;
}}

#brandTag {{
    font-size: 11px;
    font-weight: 700;
    color: {ORANGE_TEXT};
    background-color: {ORANGE_SOFT};
    border: 1px solid {ORANGE};
    border-radius: 4px;
    padding: 2px 8px;
}}

/* Pastillas de progreso de flujo */
QLabel[stepRole="pill"] {{
    background-color: {BG_CARD};
    color: {TEXT_SECONDARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 10px;
    padding: 3px 10px;
    font-size: 11px;
    font-weight: 600;
}}
QLabel[stepRole="pill"][active="true"] {{
    background-color: {ORANGE_SOFT};
    color: {ORANGE_TEXT};
    border: 1px solid {ORANGE};
}}
QLabel[stepRole="pill"][done="true"] {{
    background-color: rgba(34, 197, 94, 0.14);
    color: #86efac;
    border: 1px solid {GREEN_ZONE};
}}

/* Toolbar */
QToolBar {{
    background-color: {BG_RAIL};
    border: none;
    border-bottom: 1px solid {BORDER_SUBTLE};
    spacing: 6px;
    padding: 6px 8px;
}}
QToolBar::separator {{
    background-color: {BORDER_STRONG};
    width: 1px;
    margin: 4px 6px;
}}

/* Botones */
QPushButton {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 5px 9px;
    font-weight: 600;
    font-size: 12px;
}}
QPushButton:hover {{
    background-color: #1f1f26;
    border-color: {ORANGE};
}}
QPushButton:pressed {{
    background-color: {ORANGE_SOFT};
}}
QPushButton:checked {{
    background-color: {ORANGE_SOFT};
    border-color: {ORANGE};
    color: {ORANGE_TEXT};
}}
QPushButton:disabled {{
    background-color: {BG_INNER};
    color: {TEXT_MUTED};
    border-color: {BORDER_SUBTLE};
}}
QPushButton:focus {{
    border: 2px solid {ORANGE_BRIGHT};
}}

QPushButton[accent="primary"] {{
    background-color: {ORANGE};
    color: #09090b;
    border: 1px solid {ORANGE_BRIGHT};
    font-weight: 700;
}}
QPushButton[accent="primary"]:hover {{
    background-color: {ORANGE_HOVER};
    color: #ffffff;
}}
QPushButton[accent="primary"]:disabled {{
    background-color: #27272f;
    color: {TEXT_MUTED};
    border-color: {BORDER_SUBTLE};
}}

QPushButton[accent="danger"] {{
    background-color: rgba(239, 35, 60, 0.14);
    color: #fca5a5;
    border: 1px solid {RED_ACCENT};
}}
QPushButton[accent="danger"]:hover {{
    background-color: {RED_ACCENT};
    color: #ffffff;
}}

/* KPI Strip */
#kpiStrip {{
    background-color: {BG_RAIL};
    border-bottom: 1px solid {BORDER_SUBTLE};
}}
QFrame[card="kpi"] {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 6px;
}}
QLabel[kpiRole="label"] {{
    color: {TEXT_SECONDARY};
    font-size: 11px;
    font-weight: 600;
    background: transparent;
}}
QLabel[kpiRole="value"] {{
    color: {TEXT_PRIMARY};
    font-size: 14px;
    font-weight: 800;
    background: transparent;
}}

/* Paneles / GroupBox */
QGroupBox {{
    background-color: {BG_CARD};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 8px;
    margin-top: 10px;
    padding: 12px 8px 8px 8px;
    font-weight: 700;
    color: {ORANGE_TEXT};
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    background-color: {BG_CARD};
    color: {ORANGE_TEXT};
    font-size: 12px;
}}

/* Entradas */
QLineEdit, QSpinBox, QComboBox {{
    background-color: {BG_INNER};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    border-radius: 6px;
    padding: 5px 8px;
    min-height: 20px;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 2px solid {ORANGE_BRIGHT};
}}
QSpinBox::up-button, QSpinBox::down-button {{
    background-color: {BG_CARD};
    border-left: 1px solid {BORDER_STRONG};
    width: 18px;
}}
QSpinBox::up-button:hover, QSpinBox::down-button:hover {{
    background-color: {ORANGE_SOFT};
}}
QComboBox::drop-down {{
    border: none;
    width: 22px;
}}
QComboBox QAbstractItemView {{
    background-color: {BG_CARD};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_STRONG};
    selection-background-color: {ORANGE_SOFT};
    selection-color: {ORANGE_TEXT};
}}

/* Listas y tablas */
QListWidget, QTableWidget {{
    background-color: {BG_INNER};
    color: {TEXT_PRIMARY};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 6px;
    outline: none;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-bottom: 1px solid #1e1e26;
}}
QListWidget::item:selected {{
    background-color: {ORANGE_SOFT};
    color: {ORANGE_TEXT};
    border-left: 3px solid {ORANGE};
}}
QListWidget::item:hover {{
    background-color: #1a1a22;
}}
QHeaderView::section {{
    background-color: {BG_CARD};
    color: {TEXT_SECONDARY};
    border: none;
    border-bottom: 1px solid {BORDER_STRONG};
    padding: 6px;
    font-weight: 700;
}}

/* Visor */
QGraphicsView {{
    background-color: {BG_INNER};
    border: 1px solid {BORDER_SUBTLE};
    border-radius: 6px;
}}
QGraphicsView:focus {{
    border: 2px solid {ORANGE};
}}

/* Slider */
QSlider::groove:horizontal {{
    height: 6px;
    background: {BORDER_SUBTLE};
    border-radius: 3px;
}}
QSlider::sub-page:horizontal {{
    background: {ORANGE};
    border-radius: 3px;
}}
QSlider::handle:horizontal {{
    background: {TEXT_PRIMARY};
    border: 2px solid {ORANGE};
    width: 14px;
    height: 14px;
    margin: -5px 0;
    border-radius: 7px;
}}

/* Splitter */
QSplitter::handle {{
    background-color: {BORDER_SUBTLE};
    width: 3px;
}}
QSplitter::handle:hover {{
    background-color: {ORANGE};
}}

/* Scrollbar */
QScrollBar:vertical {{
    background: {BG_INNER};
    width: 10px;
    margin: 0;
}}
QScrollBar::handle:vertical {{
    background: {BORDER_STRONG};
    border-radius: 5px;
    min-height: 24px;
}}
QScrollBar::handle:vertical:hover {{
    background: {ORANGE};
}}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0;
}}
QScrollBar:horizontal {{
    background: {BG_INNER};
    height: 10px;
}}
QScrollBar::handle:horizontal {{
    background: {BORDER_STRONG};
    border-radius: 5px;
    min-width: 24px;
}}
QScrollBar::handle:horizontal:hover {{
    background: {ORANGE};
}}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0;
}}

/* Labels transparentes por defecto dentro de contenedores */
QLabel {{
    background: transparent;
}}
"""


def _build_light_stylesheet() -> str:
    canvas = "#f4f4f5"
    rail = "#ffffff"
    card = "#ffffff"
    inner = "#f8fafc"
    border_sub = "#e4e4e7"
    border_str = "#cbd5e1"
    txt_pri = "#09090b"
    txt_sec = "#52525b"
    txt_mut = "#94a3b8"
    return f"""
QWidget {{
    background-color: {canvas};
    color: {txt_pri};
    font-family: "Segoe UI", "Inter", system-ui, sans-serif;
    font-size: 13px;
}}

QMainWindow, QDialog {{
    background-color: {canvas};
}}

#brandHeader {{
    background-color: {rail};
    border-bottom: 2px solid {ORANGE};
}}

#brandTitle {{
    font-size: 16px;
    font-weight: 800;
    color: {txt_pri};
    background: transparent;
}}

#brandTag {{
    font-size: 11px;
    font-weight: 700;
    color: #c2410c;
    background-color: rgba(249, 115, 22, 0.14);
    border: 1px solid {ORANGE};
    border-radius: 4px;
    padding: 2px 8px;
}}

QToolBar {{
    background-color: {rail};
    border: none;
    border-bottom: 1px solid {border_sub};
    spacing: 6px;
    padding: 6px 8px;
}}

QPushButton {{
    background-color: {card};
    color: {txt_pri};
    border: 1px solid {border_str};
    border-radius: 6px;
    padding: 5px 9px;
    font-weight: 600;
    font-size: 12px;
}}
QPushButton:hover {{
    background-color: #fff7ed;
    border-color: {ORANGE};
}}
QPushButton:checked {{
    background-color: rgba(249, 115, 22, 0.14);
    border-color: {ORANGE};
    color: #c2410c;
}}
QPushButton:disabled {{
    background-color: {inner};
    color: {txt_mut};
    border-color: {border_sub};
}}
QPushButton:focus {{
    border: 2px solid {ORANGE_BRIGHT};
}}
QPushButton[accent="primary"] {{
    background-color: {ORANGE};
    color: #09090b;
    border: 1px solid {ORANGE_BRIGHT};
    font-weight: 700;
}}
QPushButton[accent="primary"]:hover {{
    background-color: {ORANGE_HOVER};
    color: #ffffff;
}}
QPushButton[accent="danger"] {{
    background-color: rgba(239, 35, 60, 0.10);
    color: #be123c;
    border: 1px solid {RED_ACCENT};
}}
QPushButton[accent="danger"]:hover {{
    background-color: {RED_ACCENT};
    color: #ffffff;
}}

QGroupBox {{
    background-color: {card};
    border: 1px solid {border_sub};
    border-radius: 8px;
    margin-top: 10px;
    padding: 12px 8px 8px 8px;
    font-weight: 700;
    color: #c2410c;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    background-color: {card};
    color: #c2410c;
    font-size: 12px;
}}

QLineEdit, QSpinBox, QComboBox {{
    background-color: {inner};
    color: {txt_pri};
    border: 1px solid {border_str};
    border-radius: 6px;
    padding: 5px 8px;
    min-height: 20px;
}}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{
    border: 2px solid {ORANGE_BRIGHT};
}}
QComboBox QAbstractItemView {{
    background-color: {card};
    color: {txt_pri};
    border: 1px solid {border_str};
    selection-background-color: rgba(249, 115, 22, 0.16);
    selection-color: #c2410c;
}}

QListWidget, QTableWidget {{
    background-color: {inner};
    color: {txt_pri};
    border: 1px solid {border_sub};
    border-radius: 6px;
}}
QListWidget::item {{
    padding: 6px 8px;
    border-bottom: 1px solid {border_sub};
}}
QListWidget::item:selected {{
    background-color: rgba(249, 115, 22, 0.16);
    color: #c2410c;
    border-left: 3px solid {ORANGE};
}}

QGraphicsView {{
    background-color: #e4e4e7;
    border: 1px solid {border_str};
    border-radius: 6px;
}}

QMenu {{
    background-color: {card};
    color: {txt_pri};
    border: 1px solid {border_str};
}}
QMenu::item:selected {{
    background-color: rgba(249, 115, 22, 0.16);
    color: #c2410c;
}}

QLabel {{
    background: transparent;
}}
"""


LIGHT_STYLESHEET = _build_light_stylesheet()


def get_stylesheet(mode: str = "dark") -> str:
    """Devuelve la hoja de estilos correspondiente al modo ('dark' o 'light')."""
    return LIGHT_STYLESHEET if mode == "light" else DARK_STYLESHEET
