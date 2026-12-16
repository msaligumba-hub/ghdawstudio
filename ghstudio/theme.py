"""GH Studio's look: colours, fonts, the app-wide style sheet and the drawn icons."""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import (QColor, QPainter, QPen, QPixmap, QIcon, QPalette, QFont, QPainterPath,
                           QPolygonF, QLinearGradient)

# palette
BG = "#0e1116"          # window
SURFACE = "#151a21"     # cards and bars
SURFACE_2 = "#1c2129"   # buttons, raised parts
INSET = "#07090c"       # wells (clock, readouts, fader slot)
BORDER = "#262c36"
BORDER_2 = "#303844"
TEXT = "#e6edf3"
TEXT_2 = "#c9d1d9"
MUTED = "#8b949e"
FAINT = "#6e7681"
ACCENT = "#1f6feb"
ACCENT_HI = "#388bfd"
GOOD = "#3fb950"
WARN = "#d29922"
BAD = "#da3633"
REC = "#e5534b"

FONT_FAMILIES = ["Segoe UI", "Inter", "Helvetica Neue", "Arial"]
MONO = "'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace"


def app_font(size=10) -> QFont:
    f = QFont()
    f.setFamilies(FONT_FAMILIES)
    f.setPointSizeF(size)
    return f


STYLE = f"""
QMainWindow, QDialog {{ background:{BG}; }}
QWidget {{ color:{TEXT_2}; }}
QToolTip {{ background:{SURFACE_2}; color:{TEXT}; border:1px solid {BORDER_2}; padding:4px 6px; }}
QLabel {{ background:transparent; }}
QPushButton, QToolButton {{ background:{SURFACE_2}; color:{TEXT_2}; border:1px solid {BORDER_2};
    border-radius:6px; padding:5px 12px; }}
QPushButton:hover, QToolButton:hover {{ background:#232a34; border-color:#3a4452; }}
QPushButton:pressed, QToolButton:pressed {{ background:#151a21; }}
QPushButton:checked, QToolButton:checked {{ background:{ACCENT}; border-color:{ACCENT_HI}; color:white; }}
QPushButton:disabled, QToolButton:disabled {{ color:#4d555f; border-color:{BORDER}; }}
QToolButton::menu-indicator {{ image:none; width:0; }}
QLineEdit, QSpinBox, QComboBox {{ background:{INSET}; color:{TEXT}; border:1px solid {BORDER_2};
    border-radius:6px; padding:4px 8px; selection-background-color:{ACCENT}; }}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus {{ border-color:{ACCENT_HI}; }}
QComboBox QAbstractItemView {{ background:{SURFACE_2}; border:1px solid {BORDER_2};
    selection-background-color:{ACCENT}; }}
QMenu {{ background:{SURFACE_2}; border:1px solid {BORDER_2}; padding:4px; }}
QMenu::item {{ padding:6px 22px 6px 12px; border-radius:4px; }}
QMenu::item:selected {{ background:{ACCENT}; color:white; }}
QMenu::separator {{ height:1px; background:{BORDER_2}; margin:4px 6px; }}
QScrollBar:vertical {{ background:transparent; width:10px; margin:0; }}
QScrollBar:horizontal {{ background:transparent; height:10px; margin:0; }}
QScrollBar::handle {{ background:#2d3541; border-radius:4px; min-height:24px; min-width:24px; }}
QScrollBar::handle:hover {{ background:#3b4554; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width:0; height:0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background:none; }}
QSlider::groove:horizontal {{ height:4px; background:{INSET}; border:1px solid {BORDER}; border-radius:2px; }}
QSlider::sub-page:horizontal {{ background:#2f81f7; border-radius:2px; }}
QSlider::handle:horizontal {{ width:14px; margin:-6px 0; border-radius:7px;
    background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #e9edf1, stop:1 #9aa3ad); }}
QSlider::groove:vertical {{ width:4px; background:{INSET}; border:1px solid {BORDER}; border-radius:2px; }}
QSlider::add-page:vertical {{ background:#2f81f7; border-radius:2px; }}
QSlider::handle:vertical {{ height:14px; margin:0 -6px; border-radius:7px;
    background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #e9edf1, stop:1 #9aa3ad); }}
QSlider:disabled {{ }}
QScrollArea {{ background:transparent; border:0; }}
QScrollArea > QWidget > QWidget {{ background:transparent; }}
QStatusBar {{ background:#0b0e12; border-top:1px solid #1d232c; color:{FAINT}; }}
QStatusBar::item {{ border:0; }}
QProgressDialog, QMessageBox, QInputDialog {{ background:{SURFACE}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width:14px; height:14px; }}
QGroupBox {{ border:1px solid {BORDER}; border-radius:8px; margin-top:14px; padding-top:6px; }}
QGroupBox::title {{ subcontrol-origin:margin; left:10px; color:{MUTED}; }}
QTabWidget::pane {{ border:0; }}
#card {{ background:{SURFACE}; border:1px solid {BORDER}; border-radius:9px; }}
#hint {{ color:{FAINT}; }}
#section {{ color:{MUTED}; font-weight:600; font-size:11px; letter-spacing:1px; padding:4px 0 2px 0; }}
"""


def apply(app):
    """Dark palette, font and style sheet for the whole app."""
    app.setStyle("Fusion")
    pal = QPalette()
    pal.setColor(QPalette.Window, QColor(BG))
    pal.setColor(QPalette.WindowText, QColor(TEXT_2))
    pal.setColor(QPalette.Base, QColor(INSET))
    pal.setColor(QPalette.AlternateBase, QColor(SURFACE))
    pal.setColor(QPalette.ToolTipBase, QColor(SURFACE_2))
    pal.setColor(QPalette.ToolTipText, QColor(TEXT))
    pal.setColor(QPalette.Text, QColor(TEXT))
    pal.setColor(QPalette.Button, QColor(SURFACE_2))
    pal.setColor(QPalette.ButtonText, QColor(TEXT_2))
    pal.setColor(QPalette.Highlight, QColor(ACCENT))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#4d555f"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#4d555f"))
    pal.setColor(QPalette.Disabled, QPalette.WindowText, QColor("#4d555f"))
    app.setPalette(pal)
    app.setFont(app_font(9.5))
    app.setStyleSheet(STYLE)


def segmented_style(compact=False, narrow=False) -> str:
    """Buttons that sit together in a rounded tray, one checked at a time."""
    pad = ("5px 9px" if narrow else "5px 12px") if compact else ("7px 11px" if narrow else "7px 16px")
    size = "12px" if compact else "13px"
    return (f"QPushButton {{ background:transparent; border:0; border-radius:5px; padding:{pad};"
            f" color:{MUTED}; font-weight:600; font-size:{size}; }}"
            f"QPushButton:hover {{ color:{TEXT}; background:#1a2029; }}"
            f"QPushButton:checked {{ background:{'#1f6feb' if compact else '#262d38'}; color:{'white' if compact else TEXT};"
            f" {'' if compact else 'border:1px solid #364050;'} }}")


def tray_style() -> str:
    return f"#tray {{ background:{BG}; border:1px solid {BORDER}; border-radius:8px; }}"


# ----------------------------------------------------------------- drawn icons
def _canvas(size):
    pm = QPixmap(size, size)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    return pm, p


def icon(name: str, color: str = TEXT_2, size: int = 40) -> QIcon:
    """Line/solid icons for the transport and menus, drawn so they look the same on every PC."""
    pm, p = _canvas(size)
    s = size / 24.0
    c = QColor(color)
    p.setPen(Qt.NoPen)
    p.setBrush(c)

    def poly(*pts):
        p.drawPolygon(QPolygonF([QPointF(x * s, y * s) for x, y in pts]))

    if name == "play":
        poly((7, 5), (19, 12), (7, 19))
    elif name == "pause":
        p.drawRoundedRect(QRectF(6.5 * s, 5 * s, 4 * s, 14 * s), s, s)
        p.drawRoundedRect(QRectF(13.5 * s, 5 * s, 4 * s, 14 * s), s, s)
    elif name == "stop":
        p.drawRoundedRect(QRectF(6 * s, 6 * s, 12 * s, 12 * s), 1.5 * s, 1.5 * s)
    elif name == "start":
        p.drawRect(QRectF(5 * s, 6 * s, 2.2 * s, 12 * s))
        poly((19, 6), (19, 18), (8.5, 12))
    elif name == "loop":
        pen = QPen(c, 2 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        path = QPainterPath()
        path.moveTo(4 * s, 13 * s)
        path.lineTo(4 * s, 11 * s)
        path.quadTo(4 * s, 7 * s, 8 * s, 7 * s)
        path.lineTo(18 * s, 7 * s)
        path.moveTo(20 * s, 11 * s)
        path.lineTo(20 * s, 13 * s)
        path.quadTo(20 * s, 17 * s, 16 * s, 17 * s)
        path.lineTo(6 * s, 17 * s)
        p.drawPath(path)
        p.setPen(Qt.NoPen)
        p.setBrush(c)
        poly((16, 4), (20, 7), (16, 10))
        poly((8, 14), (4, 17), (8, 20))
    elif name == "menu":
        for y in (6.5, 11.5, 16.5):
            p.drawRoundedRect(QRectF(4 * s, y * s, 16 * s, 2 * s), s, s)
    elif name == "gear":
        p.translate(12 * s, 12 * s)
        for k in range(8):
            p.save()
            p.rotate(k * 45)
            p.drawRoundedRect(QRectF(-1.6 * s, -9.5 * s, 3.2 * s, 4 * s), 0.8 * s, 0.8 * s)
            p.restore()
        p.drawEllipse(QPointF(0, 0), 6.5 * s, 6.5 * s)
        p.setBrush(QColor(SURFACE_2))
        p.drawEllipse(QPointF(0, 0), 2.6 * s, 2.6 * s)
    elif name == "export":
        pen = QPen(c, 2 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawLine(QPointF(12 * s, 4 * s), QPointF(12 * s, 14 * s))
        p.drawPolyline(QPolygonF([QPointF(8 * s, 8 * s), QPointF(12 * s, 4 * s), QPointF(16 * s, 8 * s)]))
        p.drawPolyline(QPolygonF([QPointF(5 * s, 13 * s), QPointF(5 * s, 19 * s), QPointF(19 * s, 19 * s),
                                  QPointF(19 * s, 13 * s)]))
    elif name == "zoom-in" or name == "zoom-out":
        pen = QPen(c, 2 * s, Qt.SolidLine, Qt.RoundCap)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(10.5 * s, 10.5 * s), 6 * s, 6 * s)
        p.drawLine(QPointF(15 * s, 15 * s), QPointF(20 * s, 20 * s))
        p.drawLine(QPointF(8 * s, 10.5 * s), QPointF(13 * s, 10.5 * s))
        if name == "zoom-in":
            p.drawLine(QPointF(10.5 * s, 8 * s), QPointF(10.5 * s, 13 * s))
    elif name == "cut":
        pen = QPen(c, 2 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        p.drawEllipse(QPointF(7 * s, 17.5 * s), 3 * s, 3 * s)
        p.drawEllipse(QPointF(17 * s, 17.5 * s), 3 * s, 3 * s)
        p.drawLine(QPointF(9 * s, 15 * s), QPointF(18 * s, 4 * s))
        p.drawLine(QPointF(15 * s, 15 * s), QPointF(6 * s, 4 * s))
    elif name == "plus":
        p.setPen(QPen(c, 2.6 * s, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(12 * s, 5 * s), QPointF(12 * s, 19 * s))
        p.drawLine(QPointF(5 * s, 12 * s), QPointF(19 * s, 12 * s))
    elif name == "fit":
        pen = QPen(c, 2 * s, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin)
        p.setPen(pen)
        p.setBrush(Qt.NoBrush)
        for sx, sy in ((1, 1), (-1, 1), (1, -1), (-1, -1)):
            cx, cy = 12 + sx * 7, 12 + sy * 6
            p.drawPolyline(QPolygonF([QPointF(cx * s, (cy - sy * 3.5) * s), QPointF(cx * s, cy * s),
                                      QPointF((cx - sx * 3.5) * s, cy * s)]))
    p.end()
    return QIcon(pm)


def logo_pixmap(size=28) -> QPixmap:
    """Three coloured faders on a dark rounded square, like the app icon."""
    pm, p = _canvas(size * 2)
    k = size * 2 / 28.0
    p.setBrush(QColor(SURFACE_2))
    p.setPen(QPen(QColor("#39414d"), 1.2 * k))
    p.drawRoundedRect(QRectF(0.6 * k, 0.6 * k, 26.8 * k, 26.8 * k), 7 * k, 7 * k)
    p.setPen(Qt.NoPen)
    for x, h, col in ((8, 9, REC), (12.5, 16, "#7cc8ef"), (17, 12, "#57ab5a")):
        p.setBrush(QColor(col))
        p.drawRoundedRect(QRectF(x * k, (22 - h) * k, 3 * k, h * k), 1.5 * k, 1.5 * k)
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def dot_pixmap(color: str, size=10) -> QPixmap:
    pm, p = _canvas(size * 2)
    p.setPen(Qt.NoPen)
    glow = QColor(color)
    glow.setAlpha(70)
    p.setBrush(glow)
    p.drawEllipse(QRectF(0, 0, size * 2, size * 2))
    p.setBrush(QColor(color))
    p.drawEllipse(QRectF(size * 0.5, size * 0.5, size, size))
    p.end()
    pm.setDevicePixelRatio(2)
    return pm


def mix(c1: str, c2: str, t: float) -> str:
    """Blend two colours: t=0 gives c1, t=1 gives c2."""
    a, b = QColor(c1), QColor(c2)
    return QColor(round(a.red() + (b.red() - a.red()) * t), round(a.green() + (b.green() - a.green()) * t),
                  round(a.blue() + (b.blue() - a.blue()) * t)).name()


def readable_on(color: str) -> str:
    """Dark or light text, whichever reads better on `color`."""
    c = QColor(color)
    lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
    return "#0e1116" if lum > 140 else "#ffffff"
