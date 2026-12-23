"""Mixer: control the CQ-18T from the laptop.

The Mixer view shows faders in two rows of 8 (inputs 1-8 over 9-16) with no scrolling, plus
pages for the other faders, one channel's sends and the FX units, with a "Sends To" list on the
right, and the three soft keys down the left. Scenes (scene recall) and Setup (connecting to the mixer) are their own
views. Each fader can have your own name and colour, kept on this laptop (the CQ's own channel
names and colours can't be set remotely). Only what Allen & Heath's CQ MIDI Protocol V1.2
exposes is wired up; everything else is shown as "set on the mixer" so nobody is misled.
Level meters come from the USB audio (the protocol has no meters), so they only move while
the CQ is plugged into this laptop by USB.
"""
from __future__ import annotations

import math

from PySide6.QtCore import Qt, Signal, QObject, QSettings, QTimer, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QFontMetrics, QPixmap, QIcon, QLinearGradient, QFont
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
                               QPushButton, QComboBox, QSlider, QToolButton, QFrame, QSpinBox,
                               QMessageBox, QSizePolicy, QStackedWidget, QButtonGroup, QScrollArea,
                               QMenu, QInputDialog, QColorDialog)

from . import cqcontrol as cq
from . import theme

ACCENT = theme.ACCENT_HI
MUTE_RED = theme.BAD
PANEL = theme.SURFACE
DARK = theme.BG

# fader position (0..1000) <-> dB, shaped like a console fader
_LAW = [(0, None), (40, -60.0), (150, -40.0), (300, -25.0), (450, -15.0), (600, -7.0),
        (750, 0.0), (870, 5.0), (1000, 10.0)]


def pos_to_db(pos: int):
    if pos <= 0:
        return None
    for (p0, d0), (p1, d1) in zip(_LAW, _LAW[1:]):
        if pos <= p1:
            if d0 is None:
                d0 = -89.0
            return d0 + (d1 - d0) * (pos - p0) / (p1 - p0)
    return 10.0


def db_to_pos(db) -> int:
    if db is None or db <= -89:
        return 0
    for (p0, d0), (p1, d1) in zip(_LAW, _LAW[1:]):
        d0 = -89.0 if d0 is None else d0
        if db <= d1:
            return int(round(p0 + (p1 - p0) * (db - d0) / (d1 - d0)))
    return 1000


def fmt_db(db) -> str:
    return "Off" if db is None else f"{db:+.1f} dB"

def _btn_style(on_color=ACCENT):
    return (f"QToolButton, QPushButton {{ background:{theme.SURFACE_2}; color:{theme.TEXT_2};"
            f" border:1px solid {theme.BORDER_2}; border-radius:6px; padding:5px 10px; font-weight:600; }}"
            "QToolButton:hover, QPushButton:hover { background:#232a34; }"
            f"QToolButton:checked, QPushButton:checked {{ background:{on_color}; color:white; border-color:{on_color}; }}"
            "QToolButton:disabled, QPushButton:disabled { color:#4d555f; border-color:#20262f; }")


# Channel processing shown on the CHANNEL page: (section, buttons, (slider, resting position))
CHANNEL_PROCESSING = (
    ("Preamp", ("48V", "Polarity"), (("Gain", 50), ("Low cut", 20))),
    ("Gate", ("On",), (("Threshold", 30), ("Release", 45))),
    ("EQ", ("On",), (("Low", 50), ("Low-mid", 50), ("High-mid", 50), ("High", 50))),
    ("Compressor", ("On",), (("Threshold", 60), ("Ratio", 30), ("Attack", 25), ("Release", 45))),
)


def _section(title: str) -> QLabel:
    lab = QLabel(title.upper())
    lab.setObjectName("section")
    return lab


def _hint(text: str) -> QLabel:
    lab = QLabel(text)
    lab.setObjectName("hint")
    lab.setWordWrap(True)
    return lab


def _card() -> QFrame:
    f = QFrame()
    f.setObjectName("card")
    return f


class _Bridge(QObject):
    update = Signal(int, int)
    status = Signal(bool, str)


# ======================================================================= controls
class Control:
    """A widget bound to one protocol parameter. `param` may change (e.g. Sends To)."""
    param: int | None = None

    def show(self, value):  # mixer -> widget
        ...


class LevelControl(QWidget, Control):
    def __init__(self, page, param=None, vertical=True, label=""):
        super().__init__()
        self.page = page
        self.param = param
        lay = QVBoxLayout(self) if vertical else QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        if label:
            lab = QLabel(label)
            lab.setFixedWidth(60 if not vertical else lab.sizeHint().width())
            lab.setStyleSheet("color:#c8ccd0;")
            lay.addWidget(lab)
        self.slider = QSlider(Qt.Vertical if vertical else Qt.Horizontal)
        self.slider.setRange(0, 1000)
        self.slider.setToolTip("Double-click for 0 dB")
        self.slider.valueChanged.connect(self._moved)
        self.slider.mouseDoubleClickEvent = lambda e: self.slider.setValue(750)
        if vertical:
            self.slider.setMinimumHeight(200)
            row = QHBoxLayout()
            row.addStretch(1)
            row.addWidget(self.slider)
            row.addStretch(1)
            lay.addLayout(row, 1)
        else:
            lay.addWidget(self.slider, 1)
        self.db = QLabel("–")
        self.db.setAlignment(Qt.AlignCenter)
        self.db.setMinimumWidth(70)
        self.db.setStyleSheet("color:#e8eaed; font-family:Consolas, monospace;")
        lay.addWidget(self.db)

    def _moved(self, pos):
        db = pos_to_db(pos)
        self.db.setText(fmt_db(db))
        if self.param is not None:
            self.page.send(self.param, cq.db_to_value(db), self)

    def show(self, value):
        self.slider.blockSignals(True)
        if value is None:
            self.slider.setValue(0)
            self.db.setText("–")
        else:
            db = cq.value_to_db(value)
            self.slider.setValue(db_to_pos(db))
            self.db.setText(fmt_db(db))
        self.slider.blockSignals(False)


class ToggleControl(QToolButton, Control):
    """Mute, mute group or DCA mute button."""

    def __init__(self, page, text="MUTE", param=None, color=MUTE_RED, on_text=None):
        super().__init__()
        self.page = page
        self.param = param
        self.off_text = text
        self.on_text = on_text or text
        self.setText(text)
        self.setCheckable(True)
        self.setMinimumHeight(30)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet(_btn_style(color))
        self.toggled.connect(self._toggled)

    def _toggled(self, on):
        self.setText(self.on_text if on else self.off_text)
        if self.param is not None:
            self.page.send(self.param, cq.mute_value(on), self)

    def show(self, value):
        self.blockSignals(True)
        self.setChecked(bool(value and value & 1))
        self.setText(self.on_text if self.isChecked() else self.off_text)
        self.blockSignals(False)


class PanControl(QWidget, Control):
    def __init__(self, page, param=None):
        super().__init__()
        self.page = page
        self.param = param
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        for t in ("L",):
            lay.addWidget(QLabel(t))
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(-100, 100)
        self.slider.setToolTip("Pan in Main LR (double-click to centre)")
        self.slider.setStyleSheet("QSlider::sub-page:horizontal { background:transparent; }")
        self.slider.valueChanged.connect(self._moved)
        self.slider.mouseDoubleClickEvent = lambda e: self.slider.setValue(0)
        lay.addWidget(self.slider, 1)
        lay.addWidget(QLabel("R"))

    def _moved(self, v):
        self.slider.setToolTip(f"Pan {'centre' if v == 0 else (f'L{-v}' if v < 0 else f'R{v}')}")
        if self.param is not None:
            self.page.send(self.param, cq.pan_to_value(v / 100), self)

    def show(self, value):
        self.slider.blockSignals(True)
        self.slider.setValue(0 if value is None else int(round(cq.value_to_pan(value) * 100)))
        self.slider.blockSignals(False)




class PanKnob(QWidget, Control):
    """A small pan knob for a fader card. Drag up/right for right, down/left for left
    (Shift for fine), scroll to nudge, double-click to centre."""
    valueChanged = Signal(int)

    def __init__(self, page, color=ACCENT, param=None):
        super().__init__()
        self.page = page
        self.param = param
        self.color = QColor(color)
        self._v = 0
        self._drag = None
        self.setFixedHeight(32)
        self.setMinimumWidth(60)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setCursor(Qt.SizeAllCursor)
        self._tip()

    def value(self):
        return self._v

    def setValue(self, v):
        v = max(-100, min(100, int(round(v))))
        if v != self._v:
            self._v = v
            self._tip()
            self.update()
            self._moved(v)

    def _tip(self):
        v = self._v
        self.setToolTip(f"Pan {self.text()} in Main LR.\nDrag to turn, scroll to nudge, double-click to centre.")

    def text(self):
        v = self._v
        return "C" if v == 0 else (f"L{-v}" if v < 0 else f"R{v}")

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def _moved(self, v):
        if self.param is not None:
            self.page.send(self.param, cq.pan_to_value(v / 100), self)

    def show(self, value):
        self._v = 0 if value is None else int(round(cq.value_to_pan(value) * 100))
        self._tip()
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.isEnabled():
            self._drag = (e.position(), self._v)

    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        p0, v0 = self._drag
        d = (e.position().x() - p0.x()) - (e.position().y() - p0.y())
        self.setValue(v0 + d * (0.25 if e.modifiers() & Qt.ShiftModifier else 1.0))

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        if self.isEnabled():
            self.setValue(0)

    def wheelEvent(self, e):
        if self.isEnabled():
            self.setValue(self._v + (e.angleDelta().y() / 120) * 5)
            e.accept()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        on = self.isEnabled()
        d = 26
        x0 = self.width() / 2 - d / 2 - 12
        rect = QRectF(x0 + 3, 3, d - 6, d - 6)
        # track arc: 270 degrees, gap at the bottom
        p.setPen(QPen(QColor("#2b323d"), 3.2, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, -45 * 16, 270 * 16)
        col = QColor(self.color) if on else QColor("#4d555f")
        span = -self._v / 100 * 135
        if abs(span) < 4:
            span = -4 if self._v >= 0 else 4
            if self._v == 0:
                p.setPen(QPen(col, 3.2, Qt.SolidLine, Qt.RoundCap))
                p.drawArc(rect, 88 * 16, 4 * 16)
        if self._v != 0:
            p.setPen(QPen(col, 3.2, Qt.SolidLine, Qt.RoundCap))
            p.drawArc(rect, 90 * 16, int(span * 16))
        # pointer
        c = rect.center()
        ang = math.radians(90 - self._v / 100 * 135)
        r = (d - 6) / 2 - 4
        p.setPen(QPen(QColor(theme.TEXT) if on else QColor("#4d555f"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(c.x() + math.cos(ang) * 2, c.y() - math.sin(ang) * 2),
                   QPointF(c.x() + math.cos(ang) * r, c.y() - math.sin(ang) * r))
        p.setPen(QColor(theme.MUTED) if on else QColor("#4d555f"))
        f = p.font()
        f.setPointSizeF(8)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(x0 + d + 4, 0, 40, self.height() - 4), Qt.AlignLeft | Qt.AlignVCenter, self.text())
        p.end()


class StripMeter(QWidget):
    """A slim level meter: what arrives from the CQ over USB for this input. The CQ's control
    protocol sends no meters, so it only moves while the mixer is plugged in by USB."""

    def __init__(self):
        super().__init__()
        self.setFixedWidth(7)
        self.level = 0.0
        self.hold = 0.0
        self.hold_count = 0
        self.active = False
        self.setToolTip("Level arriving over USB from the CQ.\n"
                        "Plug the CQ into this laptop by USB to see it move.")

    def set_level(self, peak):
        if peak is None:
            if self.active or self.level:
                self.active, self.level, self.hold = False, 0.0, 0.0
                self.update()
            return
        self.active = True
        db = 20 * math.log10(peak) if peak > 1e-6 else -120
        lv = max(0.0, min(1.0, (db + 60) / 60))
        self.level = max(lv, self.level - 0.035)
        if lv >= self.hold:
            self.hold, self.hold_count = lv, 30
        elif self.hold_count > 0:
            self.hold_count -= 1
        else:
            self.hold = max(0.0, self.hold - 0.015)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.setPen(Qt.NoPen)
        p.setBrush(QColor(theme.INSET))
        p.drawRoundedRect(QRectF(0, 0, w, h), 2, 2)
        p.setPen(QPen(QColor("#20262f"), 1))
        p.setBrush(Qt.NoBrush)
        p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 2, 2)
        if self.level > 0:
            g = QLinearGradient(0, h, 0, 0)
            g.setColorAt(0.0, QColor("#2ea043"))
            g.setColorAt(0.6, QColor("#3fb950"))
            g.setColorAt(0.8, QColor("#d29922"))
            g.setColorAt(0.95, QColor("#e5534b"))
            lh = (h - 2) * self.level
            p.fillRect(QRectF(1.5, h - 1 - lh, w - 3, lh), g)
        if self.hold > 0.01:
            y = h - 1 - (h - 2) * self.hold
            p.fillRect(QRectF(1.5, y, w - 3, 2), QColor("#e3b341"))
        p.end()
# ======================================================================= fader strip
# Colours a fader can take. The first is "no colour" (the type's default).
STRIP_COLORS = [
    ("Default", None), ("Red", "#e5534b"), ("Orange", "#f0883e"), ("Yellow", "#e3b341"),
    ("Green", "#57ab5a"), ("Teal", "#39c5bb"), ("Blue", "#6cb6ff"), ("Purple", "#b083f0"),
    ("Pink", "#f47fb3"), ("Grey", "#9ea7b3"), ("White", "#e6edf3"),
]
TYPE_COLORS = {"ip": "#7cc8ef", "st": "#b083f0", "usb": "#b083f0", "bt": "#b083f0",
               "fx": "#57ab5a", "m": "#f0a35e", "dca": "#c9a0ff"}
SCALE_MARKS = [10, 5, 0, -5, -10, -20, -30, -40, -60, None]
SCALE_MARKS_NARROW = [10, 0, -10, -30, None]


def type_color(key: str) -> str:
    for prefix in ("dca", "usb", "ip", "st", "bt", "fx", "m"):
        if key.startswith(prefix):
            return TYPE_COLORS[prefix]
    return ACCENT


def display_name(custom: str | None, track: str | None, default: str) -> str:
    """The name a fader shows: yours first, then the recording track's name, then the channel's own."""
    if custom and custom.strip():
        return custom.strip()
    if track and track.strip() and not track.startswith("Input "):
        return track.strip()
    return default


def valid_color(c) -> str | None:
    c = (c or "").strip()
    if len(c) == 7 and c.startswith("#"):
        try:
            int(c[1:], 16)
            return c.lower()
        except ValueError:
            pass
    return None




class Fader(QWidget):
    """A console-style fader with a dB scale. Drag anywhere on it to move it (Shift for fine),
    scroll to nudge, double-click for 0 dB. Clicking doesn't jump, so a stray click can't
    change the live sound."""
    valueChanged = Signal(int)

    def __init__(self, color=ACCENT):
        super().__init__()
        self._value = 0
        self.color = QColor(color)
        self.narrow = False
        self._drag = None
        self.setMinimumHeight(90)
        self.setMinimumWidth(62)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setFocusPolicy(Qt.WheelFocus)
        self.setCursor(Qt.SizeVerCursor)
        self.setToolTip("Drag to move (hold Shift for fine moves), scroll to nudge, double-click for 0 dB")

    # -- value
    def value(self):
        return self._value

    def setValue(self, v):
        v = max(0, min(1000, int(v)))
        if v != self._value:
            self._value = v
            self.update()
            self.valueChanged.emit(v)

    def set_color(self, color):
        self.color = QColor(color)
        self.update()

    def set_narrow(self, on):
        self.narrow = on
        self.update()

    # -- geometry
    def _small(self):
        return self.narrow or self.width() < 96 or self.height() < 230

    def _metrics(self):
        small = self._small()
        r = 9                              # half the cap's height
        top, bottom = r + 3, r + 3
        scale_w = 22 if small else 28
        track_x = scale_w + 6 + 15
        return r, top, bottom, scale_w, track_x

    def _y(self, v):
        r, top, bottom, *_ = self._metrics()
        span = max(1, self.height() - top - bottom)
        return self.height() - bottom - v / 1000 * span

    # -- events
    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.isEnabled():
            self._drag = (e.position().y(), self._value)
            self.setFocus()

    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        y0, v0 = self._drag
        r, top, bottom, *_ = self._metrics()
        span = max(1, self.height() - top - bottom)
        dv = (y0 - e.position().y()) / span * 1000
        if e.modifiers() & Qt.ShiftModifier:
            dv /= 4
        self.setValue(v0 + dv)

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        if self.isEnabled():
            self.setValue(750)

    def wheelEvent(self, e):
        if self.isEnabled():
            steps = e.angleDelta().y() / 120
            self.setValue(self._value + steps * (3 if e.modifiers() & Qt.ShiftModifier else 10))
            e.accept()

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key_Up, Qt.Key_Down):
            self.setValue(self._value + (5 if e.key() == Qt.Key_Up else -5))
        else:
            super().keyPressEvent(e)

    # -- drawing
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r, top, bottom, scale_w, track_x = self._metrics()
        enabled = self.isEnabled()
        col = QColor(self.color) if enabled else QColor("#4d555f")
        small = self._small()
        f = QFont(p.font())
        f.setFamilies(["Cascadia Mono", "Consolas", "DejaVu Sans Mono"])
        f.setPointSizeF(7 if small else 7.5)
        p.setFont(f)
        # scale
        for mark in (SCALE_MARKS_NARROW if small else SCALE_MARKS):
            y = self._y(db_to_pos(mark))
            p.setPen(QColor(theme.FAINT) if enabled else QColor("#3d444d"))
            text = "∞" if mark is None else str(mark)
            p.drawText(QRectF(0, y - 7, scale_w - 7, 14), Qt.AlignRight | Qt.AlignVCenter, text)
            p.setPen(QPen(QColor("#39414d"), 1))
            p.drawLine(QPointF(scale_w - 4, y), QPointF(scale_w + 1, y))
        # slot
        y_top, y_bot = self._y(1000), self._y(0)
        y_val = self._y(self._value)
        p.setPen(QPen(QColor("#20262f"), 1))
        p.setBrush(QColor(theme.INSET))
        p.drawRoundedRect(QRectF(track_x - 3, y_top - 4, 6, y_bot - y_top + 8), 3, 3)
        glow = QColor(col)
        glow.setAlpha(110 if enabled else 50)
        p.setPen(Qt.NoPen)
        p.setBrush(glow)
        p.drawRoundedRect(QRectF(track_x - 1, y_val, 2, max(0, y_bot - y_val)), 1, 1)
        # cap: brushed-metal look with the strip's colour as its line
        cw, ch = 30, r * 2
        cap = QRectF(track_x - cw / 2, y_val - ch / 2, cw, ch)
        p.setBrush(QColor(0, 0, 0, 110))
        p.drawRoundedRect(cap.translated(0, 2), 3, 3)
        g = QLinearGradient(0, cap.top(), 0, cap.bottom())
        if enabled:
            g.setColorAt(0.0, QColor("#eef1f4"))
            g.setColorAt(0.45, QColor("#a3abb5"))
            g.setColorAt(0.5, QColor("#737b85"))
            g.setColorAt(1.0, QColor("#bcc3cb"))
        else:
            g.setColorAt(0.0, QColor("#5b626b"))
            g.setColorAt(1.0, QColor("#3d434b"))
        p.setBrush(g)
        p.setPen(QPen(QColor(0, 0, 0, 120), 1))
        p.drawRoundedRect(cap, 3, 3)
        p.setPen(Qt.NoPen)
        p.setBrush(col)
        p.drawRoundedRect(QRectF(cap.left() + 3, y_val - 1, cw - 6, 2), 1, 1)
        if self.hasFocus():
            p.setPen(QPen(QColor(theme.ACCENT_HI), 1))
            p.setBrush(Qt.NoBrush)
            p.drawRoundedRect(cap.adjusted(-2, -2, 2, 2), 4, 4)
        p.end()

    def focusInEvent(self, e):
        super().focusInEvent(e)
        self.update()

    def focusOutEvent(self, e):
        super().focusOutEvent(e)
        self.update()


class StripLevel(QWidget, Control):
    """The dB readout and fader of a strip, with an optional level meter beside the fader."""

    def __init__(self, page, color, param=None, meter=False):
        super().__init__()
        self.page = page
        self.param = param
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        self.db = QLabel("–")
        self.db.setAlignment(Qt.AlignCenter)
        self.db.setFixedHeight(22)
        lay.addWidget(self.db)
        row = QHBoxLayout()
        row.setContentsMargins(0, 4, 2, 4)
        row.setSpacing(2)
        self.fader = Fader(color)
        self.fader.valueChanged.connect(self._moved)
        row.addWidget(self.fader, 1)
        self.meter = StripMeter() if meter else None
        if self.meter:
            row.addWidget(self.meter)
        lay.addLayout(row, 1)
        self.set_color(color)

    # the Channel page and Sends To code use .slider like LevelControl
    @property
    def slider(self):
        return self.fader

    def set_color(self, color):
        self.fader.set_color(color)
        self.db.setStyleSheet(f"QLabel {{ color:{color}; font-size:11.5px; font-family:{theme.MONO};"
                              f" background:{theme.INSET}; border:1px solid #20262f; border-radius:5px;"
                              " margin:0 6px; }")

    def _moved(self, pos):
        db = pos_to_db(pos)
        self.db.setText("-∞" if db is None else f"{db:+.1f}")
        if self.param is not None:
            self.page.send(self.param, cq.db_to_value(db), self)

    def show(self, value):
        self.fader.blockSignals(True)
        if value is None:
            self.fader.setValue(0)
            self.db.setText("–")
        else:
            db = cq.value_to_db(value)
            self.fader.setValue(db_to_pos(db))
            self.db.setText("-∞" if db is None else f"{db:+.1f}")
        self.fader.blockSignals(False)


def strip_badge(key: str) -> str:
    """The short tag in a fader card's corner: 1-16 for inputs, ST1, USB, FX2, LR, Out3, DCA1…"""
    if key.startswith("ip"):
        return key[2:]
    if key.startswith("m-"):
        rest = key[2:]
        if rest == "mainlr":
            return "LR"
        if rest.startswith("out"):
            return "OUT" + rest[3:]
        return rest.upper()
    return key.upper()


class Strip(QFrame):
    """One fader card: a header in your colour with the channel number and your name, pan,
    dB, fader (with a level meter on inputs), MUTE and SEL. Click the name or SEL to open the
    channel; right-click the header (or press ✎) to rename or colour it."""

    def __init__(self, page, key, default_label, source=None, with_pan=True, mute=True):
        super().__init__()
        self.page = page
        self.key = key
        self.source = source
        self.default_label = default_label
        self.custom_name = page.qs.value(f"strips/{key}/name", "") or ""
        self.custom_color = valid_color(page.qs.value(f"strips/{key}/color", ""))
        self.track_name = None
        self.selected = False
        self.setObjectName("strip")
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.menu(self.mapToGlobal(pos)))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 6)
        lay.setSpacing(3)

        self.head = QFrame()
        self.head.setObjectName("head")
        self.head.setFixedHeight(28)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(6, 0, 2, 0)
        hl.setSpacing(5)
        self.badge = QLabel(strip_badge(key))
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setMinimumWidth(20)
        hl.addWidget(self.badge)
        self.name = QPushButton()
        self.name.setFlat(True)
        self.name.setCursor(Qt.PointingHandCursor)
        self.name.clicked.connect(lambda: page.open_channel(self.source) if self.source else None)
        self.name.setContextMenuPolicy(Qt.CustomContextMenu)
        self.name.customContextMenuRequested.connect(lambda pos: self.menu(self.name.mapToGlobal(pos)))
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        hl.addWidget(self.name, 1)
        self.edit_btn = QToolButton()
        self.edit_btn.setText("✎")
        self.edit_btn.setAutoRaise(True)
        self.edit_btn.setToolTip("Rename or colour this fader")
        self.edit_btn.setStyleSheet(f"QToolButton {{ color:{theme.FAINT}; border:0; background:transparent;"
                                    " padding:0 3px; } QToolButton:hover { color:white; }")
        self.edit_btn.clicked.connect(lambda: self.menu(self.edit_btn.mapToGlobal(self.edit_btn.rect().bottomLeft())))
        hl.addWidget(self.edit_btn)
        self.edit_btn.setVisible(False)     # shows while the pointer is on the card
        self.head.setContextMenuPolicy(Qt.CustomContextMenu)
        self.head.customContextMenuRequested.connect(lambda pos: self.menu(self.head.mapToGlobal(pos)))
        lay.addWidget(self.head)
        # kept for callers that show the channel's own name under yours
        self.sub = QLabel(default_label)
        self.sub.hide()

        body = QVBoxLayout()
        body.setContentsMargins(6, 0, 6, 0)
        body.setSpacing(3)
        self.pan = PanKnob(page, self.color()) if with_pan else None
        if self.pan:
            body.addWidget(self.pan)
        self.level = StripLevel(page, self.color(), meter=not key.startswith("dca"))
        body.addWidget(self.level, 1)
        btns = QHBoxLayout()
        btns.setSpacing(5)
        self.mute = ToggleControl(page, "MUTE", on_text="MUTED") if mute else None
        if self.mute:
            self.mute.setMinimumHeight(28)
            self.mute.setStyleSheet(self._button_qss(theme.BAD, glow=True))
            btns.addWidget(self.mute, 3)
        self.sel = None
        if source is not None:
            self.sel = QPushButton("SEL")
            self.sel.setMinimumHeight(28)
            self.sel.setToolTip("Open this channel: its pan, Main LR level and every send")
            self.sel.setStyleSheet(self._button_qss(theme.ACCENT))
            self.sel.clicked.connect(lambda: page.open_channel(self.source))
            btns.addWidget(self.sel, 2)
        if not self.mute and not self.sel:
            btns.addSpacing(28)
        body.addLayout(btns)
        lay.addLayout(body, 1)
        self.set_narrow(True)

    @staticmethod
    def _button_qss(on, glow=False):
        return (f"QToolButton, QPushButton {{ background:#212833; border:1px solid {theme.BORDER_2}; border-radius:6px;"
                f" color:{theme.MUTED}; font-weight:700; font-size:11px; padding:3px 2px; }}"
                "QToolButton:hover, QPushButton:hover { color:white; background:#283040; }"
                f"QToolButton:checked, QPushButton:checked {{ background:{on}; border-color:{theme.mix(on, '#ffffff', 0.25)};"
                " color:white; }"
                "QToolButton:disabled, QPushButton:disabled { color:#3d444d; border-color:#20262f; background:#1a1f26; }")

    def controls(self):
        return [c for c in (self.pan, self.level, self.mute) if c is not None]

    def color(self) -> str:
        return self.custom_color or type_color(self.key)

    def label(self) -> str:
        return display_name(self.custom_name, self.track_name, self.default_label)

    def set_narrow(self, on):
        """Strips share the width of the page."""
        self.narrow = on
        self.setMinimumWidth(72)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.refresh()

    def _fit_name(self):
        fm = QFontMetrics(self.name.font())
        room = max(30, self.name.width() - 4)
        self.name.setText(fm.elidedText(self.label(), Qt.ElideRight, room))
        self.name.setToolTip(f"{self.label()}  ({self.default_label})\n"
                             "Click to open this channel. Right-click to rename or colour it.")

    def refresh(self):
        col = self.color()
        self.name.setStyleSheet("QPushButton { color:#f0f3f6; font-weight:700; font-size:12.5px; border:0;"
                                " background:transparent; text-align:left; padding:0; }"
                                "QPushButton:hover { color:white; text-decoration:underline; }")
        self.badge.setStyleSheet(f"QLabel {{ background:{col}; color:{theme.readable_on(col)}; border-radius:4px;"
                                 " font-size:10px; font-weight:800; padding:1px 4px; }")
        self.head.setStyleSheet(f"#head {{ border:0; border-bottom:2px solid {col};"
                                "border-top-left-radius:8px; border-top-right-radius:8px;"
                                " background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
                                f" stop:0 {theme.mix('#1a1f27', col, 0.32)}, stop:1 #1a1f27); }}")
        self._fit_name()
        self.level.set_color(col)
        if self.pan:
            self.pan.set_color(col)
        self.set_selected(self.selected)

    def set_selected(self, on):
        self.selected = on
        border = self.color() if on else "#262d38"
        self.setStyleSheet(f"#strip {{ border:{2 if on else 1}px solid {border}; border-radius:9px;"
                           " background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #1a1f27, stop:1 #151a21); }")

    def menu(self, at):
        m = QMenu(self)
        m.addAction("Rename…", self.rename)
        cm = m.addMenu("Colour")
        for name, c in STRIP_COLORS:
            act = cm.addAction(self._swatch(c or type_color(self.key)), name)
            act.setCheckable(True)
            act.setChecked((self.custom_color or None) == c)
            act.triggered.connect(lambda _=False, c=c: self.set_custom(color=c or ""))
        cm.addSeparator()
        cm.addAction("Other colour…", self.pick_color)
        if self.source and self.source.key.startswith("ip"):
            same = m.addMenu("Colour these inputs the same")
            for label, rng in (("Inputs 1-4", range(1, 5)), ("Inputs 5-8", range(5, 9)),
                               ("Inputs 9-12", range(9, 13)), ("Inputs 13-16", range(13, 17)),
                               ("Inputs 1-16", range(1, 17))):
                same.addAction(label, lambda rng=rng: self.page.color_strips(
                    [f"ip{i}" for i in rng], self.custom_color or ""))
        m.addSeparator()
        reset = m.addAction("Reset name and colour", lambda: self.set_custom(name="", color=""))
        reset.setEnabled(bool(self.custom_name or self.custom_color))
        m.exec(at)

    @staticmethod
    def _swatch(c):
        pm = QPixmap(14, 14)
        pm.fill(QColor(c))
        return QIcon(pm)

    def rename(self):
        text, ok = QInputDialog.getText(self, "Rename fader",
                                        f"Name for {self.default_label} (for example Pastor's mic, Keys, Drums).\n"
                                        "Leave it empty to go back to the channel's own name.",
                                        text=self.custom_name)
        if ok:
            self.set_custom(name=text.strip()[:40])

    def pick_color(self):
        c = QColorDialog.getColor(QColor(self.color()), self, "Fader colour")
        if c.isValid():
            self.set_custom(color=c.name())

    def set_custom(self, name=None, color=None):
        if name is not None:
            self.custom_name = name
            self.page.qs.setValue(f"strips/{self.key}/name", name)
        if color is not None:
            self.custom_color = valid_color(color)
            self.page.qs.setValue(f"strips/{self.key}/color", self.custom_color or "")
        self.refresh()
        self.page.strip_changed(self)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit_name)     # after the name button has its new width

    def enterEvent(self, e):
        super().enterEvent(e)
        self.edit_btn.setVisible(True)
        QTimer.singleShot(0, self._fit_name)

    def leaveEvent(self, e):
        super().leaveEvent(e)
        self.edit_btn.setVisible(False)
        QTimer.singleShot(0, self._fit_name)


class SendStrip(QFrame):
    """A compact fader card on the FX page: a channel's send to one FX unit (or that unit's
    send master / return). Its name and colour follow the channel's main fader card."""

    def __init__(self, page, key, param, badge=None, title=None):
        super().__init__()
        self.page = page
        self.key = key
        self.title = title
        self.setObjectName("sendstrip")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 6)
        lay.setSpacing(3)
        self.head = QFrame()
        self.head.setObjectName("head")
        self.head.setFixedHeight(26)
        hl = QHBoxLayout(self.head)
        hl.setContentsMargins(6, 0, 4, 0)
        hl.setSpacing(5)
        self.badge = QLabel(badge or strip_badge(key))
        self.badge.setAlignment(Qt.AlignCenter)
        self.badge.setMinimumWidth(20)
        hl.addWidget(self.badge)
        self.name = QLabel()
        self.name.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        hl.addWidget(self.name, 1)
        lay.addWidget(self.head)
        body = QVBoxLayout()
        body.setContentsMargins(5, 0, 5, 0)
        self.level = StripLevel(page, ACCENT, param=param)
        body.addWidget(self.level, 1)
        lay.addLayout(body, 1)
        self.setMinimumWidth(52)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setStyleSheet("#sendstrip { border:1px solid #262d38; border-radius:9px;"
                           " background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #1a1f27, stop:1 #151a21); }")

    def _source_strip(self):
        st = self.page.strips.get(self.key)
        if st is None and self.key.startswith("m-"):
            st = self.page.master_strips.get(self.key[2:].replace("fx", "FX "))
        return st

    def label(self):
        st = self._source_strip()
        return self.title or (st.label() if st else self.key)

    def color(self):
        st = self._source_strip()
        return st.color() if st else ACCENT

    def refresh(self):
        col = self.color()
        self.badge.setStyleSheet(f"QLabel {{ background:{col}; color:{theme.readable_on(col)}; border-radius:4px;"
                                 " font-size:10px; font-weight:800; padding:1px 4px; }")
        self.name.setStyleSheet("QLabel { color:#f0f3f6; font-weight:700; font-size:12px; background:transparent; }")
        self.head.setStyleSheet(f"#head {{ border:0; border-bottom:2px solid {col};"
                                "border-top-left-radius:8px; border-top-right-radius:8px;"
                                " background:qlineargradient(x1:0,y1:0,x2:1,y2:0,"
                                f" stop:0 {theme.mix('#1a1f27', col, 0.32)}, stop:1 #1a1f27); }}")
        self.level.set_color(col)
        self._fit()

    def _fit(self):
        fm = QFontMetrics(self.name.font())
        self.name.setText(fm.elidedText(self.label(), Qt.ElideRight, max(20, self.name.width() - 2)))
        self.name.setToolTip(self.label())

    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self._fit)


class SoftKey(QPushButton):
    """One of the CQ's three soft keys. It does whatever it's assigned to on the mixer;
    right-click to give it your own label (kept on this laptop)."""

    def __init__(self, page, n):
        super().__init__()
        self.page = page
        self.n = n
        self.setMinimumHeight(64)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._rename)
        self.pressed.connect(lambda: page._soft_key(n, True))
        self.released.connect(lambda: page._soft_key(n, False))
        self.setStyleSheet(f"QPushButton {{ background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #2a313c,"
                           f" stop:1 #1f252e); border:1px solid {theme.BORDER_2}; border-radius:8px; color:{theme.TEXT};"
                           " font-weight:700; font-size:11px; padding:4px 2px; }"
                           "QPushButton:hover { border-color:#4a5462; }"
                           f"QPushButton:pressed {{ background:{theme.ACCENT}; border-color:{theme.ACCENT_HI}; }}"
                           "QPushButton:disabled { color:#3d444d; border-color:#20262f; background:#1a1f26; }")
        self.refresh()

    def label(self):
        return self.page.qs.value(f"softkeys/{self.n}/name", "") or ""

    def refresh(self):
        name = self.label()
        self.setText(f"{self.n}\n{name}" if name else f"{self.n}")
        self.setToolTip(f"Soft key {self.n}{': ' + name if name else ''}\n"
                        "Press it to do what it's assigned to on the mixer. Right-click to label it.")

    def _rename(self, _pos=None):
        text, ok = QInputDialog.getText(self, "Label soft key",
                                        f"Label for soft key {self.n} (for example Mute FX, Tap tempo).\n"
                                        "What the key does is set on the mixer.", text=self.label())
        if ok:
            self.page.qs.setValue(f"softkeys/{self.n}/name", text.strip()[:14])
            self.refresh()


# ======================================================================= the page
SOURCE_BY_KEY = {s.key: s for s in cq.SOURCES}
FADER_PAGES = ["Inputs 1-16", "ST / USB / BT + FX returns", "Outputs", "DCAs"]
OUT_MIXES = [f"Out {k}" for k in range(1, 7)]
FX_MIXES = [f"FX {k}" for k in range(1, 5)]

MIXER_ONLY_CHANNEL = ("Gain and Auto Gain, 48V phantom power, polarity, input source (Analogue / SD / USB), "
                      "stereo link, high-pass filter, gate, PEQ, compressor and channel names")
MIXER_ONLY_ALL = [
    ("Inputs", "gain, Auto Gain / Gain Assistant, 48V, polarity, input source, stereo link, names and colours"),
    ("Processing", "HPF, gate, PEQ, compressor, and the output PEQ / GEQ / FBA"),
    ("Outputs", "EQ type, pre/post-fader send setting, output source point, delay, stereo link"),
    ("FX", "effect type and its settings (reverb size, delay time, FX Assist), unit mode, mute mode"),
    ("USB / SD", "stream mode, sample rate, source point, channel assignment 17-24, and the mixer's own SD recorder"),
    ("Other", "Bluetooth, AMM (auto mic mixer), soft control assignment, footswitch, custom layer, "
              "DCA and mute group membership, network setup, headphone levels, saving scenes, meters"),
]


VIEW_NAMES = ["Inputs 1–16", "ST · USB · BT · FX", "Outputs", "DCAs", "Channel", "FX units"]
MIX_COLORS = {"Main LR": "#e6edf3", "Out 1": "#6cb6ff", "Out 2": "#6cb6ff", "Out 3": "#39c5bb",
              "Out 4": "#39c5bb", "Out 5": "#b083f0", "Out 6": "#b083f0", "FX 1": "#57ab5a",
              "FX 2": "#57ab5a", "FX 3": "#57ab5a", "FX 4": "#57ab5a"}


class MixerPage(QWidget):
    PAGES = ["HOME", "FADER", "CHANNEL", "FX", "CONFIG"]      # pages of self.stack
    connection_changed = Signal(bool, str)     # connected?, text for the top bar
    strips_recolored = Signal()                # a fader's name or colour changed
    audio_settings_requested = Signal()

    def __init__(self, track_names=None, parent=None):
        super().__init__(parent)
        self.qs = QSettings("Greater Heights", "GH Studio")
        self.conn = cq.CQConnection()
        self.bridge = _Bridge()
        self.bridge.update.connect(self._on_update)
        self.bridge.status.connect(self._on_status)
        self.conn.on_update = lambda p, v: self.bridge.update.emit(p, v)
        self.conn.on_status = lambda ok, m: self.bridge.status.emit(ok, m)
        self.track_names = track_names or (lambda: {})
        self.mix = "Main LR"
        self.selected = SOURCE_BY_KEY["ip1"]
        self.controls: list[Control] = []
        self.section = "mixer"

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # the row under the top bar: which faders (or the Channel / FX pages) to show
        self.sub_bar = QFrame()
        self.sub_bar.setObjectName("subbar")
        self.sub_bar.setFixedHeight(44)
        self.sub_bar.setStyleSheet(f"#subbar {{ background:#11151b; border-bottom:1px solid #1d232c; }}"
                                   + theme.tray_style())
        sb = QHBoxLayout(self.sub_bar)
        sb.setContentsMargins(14, 0, 14, 0)
        sb.setSpacing(10)
        tray = QFrame()
        tray.setObjectName("tray")
        tray.setFixedHeight(32)
        tl = QHBoxLayout(tray)
        tl.setContentsMargins(2, 2, 2, 2)
        tl.setSpacing(2)
        self.view_group = QButtonGroup(self)
        self.view_group.setExclusive(True)
        self.view_buttons = []
        for i, name in enumerate(VIEW_NAMES):
            if i == 4:
                gap = QFrame()
                gap.setFixedSize(1, 18)
                gap.setStyleSheet(f"background:{theme.BORDER_2};")
                tl.addSpacing(4)
                tl.addWidget(gap)
                tl.addSpacing(4)
            b = QPushButton(name)
            b.setCheckable(True)
            b.setStyleSheet(theme.segmented_style(compact=True))
            self.view_buttons.append(b)
            self.view_group.addButton(b, i)
            tl.addWidget(b)
        self.view_group.idClicked.connect(self._show_view)
        sb.addWidget(tray)
        sb.addStretch(1)
        self.live_hint = QLabel("Changes here change the live sound straight away · "
                                "Right-click a name to rename or colour it")
        self.live_hint.setObjectName("hint")
        self.live_hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.live_hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        sb.addWidget(self.live_hint)
        outer.addWidget(self.sub_bar)

        body = QHBoxLayout()
        body.setContentsMargins(14, 10, 14, 10)
        body.setSpacing(10)
        body.addWidget(self._build_soft_keys())
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_home())
        self.stack.addWidget(self._build_fader())
        self.stack.addWidget(self._build_channel())
        self.stack.addWidget(self._build_fx())
        self.stack.addWidget(self._build_config())
        body.addWidget(self.stack, 1)
        self.sends_col = self._build_sends_to()
        body.addWidget(self.sends_col)
        outer.addLayout(body, 1)

        self._how_changed(0)
        self._style_channel_buttons()
        self._set_mix("Main LR")
        self.select_channel(self.selected)
        self._set_enabled(False)
        last = self.qs.value("fader_page", 0)
        try:
            last = int(last)
        except (TypeError, ValueError):
            last = 0
        self._show_view(last if 0 <= last < len(FADER_PAGES) else 0, save=False)
        self.show_section("mixer")

    # ------------------------------------------------------------------ building
    def _build_connect_bar(self):
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Connect by"))
        self.how = QComboBox()
        self.how.addItems(["Network (Wi-Fi / Ethernet)", "USB MIDI"])
        self.how.currentIndexChanged.connect(self._how_changed)
        bar.addWidget(self.how)
        self.ip = QLineEdit(self.qs.value("cq_ip", ""))
        self.ip.setPlaceholderText("Mixer IP address, e.g. 192.168.1.70")
        self.ip.setFixedWidth(230)
        self.ip.returnPressed.connect(lambda: None if self.conn.connected else self._toggle_connect())
        bar.addWidget(self.ip)
        self.midi_port = QComboBox()
        self.midi_port.setMinimumWidth(220)
        bar.addWidget(self.midi_port)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.setStyleSheet(f"QPushButton {{ background:{theme.ACCENT}; border-color:{theme.ACCENT_HI};"
                                       " color:white; font-weight:600; padding:6px 18px; }")
        self.connect_btn.clicked.connect(self._toggle_connect)
        bar.addWidget(self.connect_btn)
        self.refresh_btn = QPushButton("Read from mixer")
        self.refresh_btn.setToolTip("Ask the mixer for its current faders, mutes, pans and sends")
        self.refresh_btn.clicked.connect(self.request_all)
        bar.addWidget(self.refresh_btn)
        bar.addStretch(1)
        return bar

    def _register(self, *ctrls):
        self.controls.extend(ctrls)

    # ---- SCENES (the CQ app's HOME page)
    def _build_home(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        card = _card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 14)
        cl.addWidget(_section("Scenes"))
        grid = QGridLayout()
        grid.setSpacing(8)
        self.scene_quick = []
        for n in range(1, 11):
            b = QPushButton(f"Scene {n}")
            b.setMinimumHeight(54)
            b.setStyleSheet(_btn_style() + "QPushButton { font-size:14px; }")
            b.clicked.connect(lambda _=False, n=n: self._recall_scene(n))
            grid.addWidget(b, (n - 1) // 5, (n - 1) % 5)
            self.scene_quick.append(b)
        cl.addLayout(grid)
        row = QHBoxLayout()
        row.addWidget(QLabel("Other scene"))
        self.scene = QSpinBox()
        self.scene.setRange(1, 100)
        row.addWidget(self.scene)
        self.scene_btn = QPushButton("Recall")
        self.scene_btn.setStyleSheet(_btn_style())
        self.scene_btn.clicked.connect(lambda: self._recall_scene(self.scene.value()))
        row.addWidget(self.scene_btn)
        row.addSpacing(12)
        row.addWidget(_hint("Recall only. Save and name scenes on the mixer or in the CQ app."), 1)
        cl.addLayout(row)
        lay.addWidget(card)

        card = _card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 14)
        cl.addWidget(_section("Recording"))
        cl.addWidget(_hint("Multitrack recording to this laptop is on the Record page: every CQ input arrives "
                           "over USB as its own track. The mixer's own SD card recorder can't be started from here."))
        lay.addWidget(card)
        lay.addStretch(1)
        return w

    # ---- FADER
    def _build_fader(self):
        """Faders in two rows of 8 that fit the window without scrolling. Inputs 1-8 sit
        on top and 9-16 below; the other faders are on their own pages of the same layout."""
        self.fader_pages = QStackedWidget()
        self.strips: dict[str, Strip] = {}
        self.all_strips: list[Strip] = []

        def page():
            pw = QWidget()
            grid = QGridLayout(pw)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(8)
            for c in range(8):
                grid.setColumnStretch(c, 1)
                grid.setColumnMinimumWidth(c, 72)
            grid.setRowStretch(0, 1)
            grid.setRowStretch(1, 1)
            self.fader_pages.addWidget(pw)
            return grid

        def add(grid, st, row, col):
            grid.addWidget(st, row, col)
            self.all_strips.append(st)
            self._register(*st.controls())

        # 1: Inputs 1-8 on top, 9-16 below
        grid = page()
        for s in cq.SOURCES[:16]:
            st = Strip(self, s.key, s.label, source=s)
            i = int(s.key[2:]) - 1
            add(grid, st, i // 8, i % 8)
            self.strips[s.key] = st
        # 2: ST 1, ST 2, USB, BT on top, FX returns below
        grid = page()
        for i, s in enumerate(cq.SOURCES[16:20]):
            st = Strip(self, s.key, s.label, source=s)
            add(grid, st, 0, i)
            self.strips[s.key] = st
        for i, s in enumerate(cq.SOURCES[20:24]):
            st = Strip(self, s.key, s.label, source=s)
            add(grid, st, 1, i)
            self.strips[s.key] = st
        # 3: Main LR and Out 1-6 on top, FX sends 1-4 below
        grid = page()
        self.master_strips: dict[str, Strip] = {}
        for i, mix in enumerate(["Main LR"] + OUT_MIXES + FX_MIXES):
            key = "m-" + mix.lower().replace(" ", "")
            st = Strip(self, key, mix, with_pan=False, mute=cq.master_mute_param(mix) is not None)
            st.level.param = cq.master_level_param(mix)
            if st.mute:
                st.mute.param = cq.master_mute_param(mix)
            add(grid, st, 0 if i < 7 else 1, i if i < 7 else i - 7)
            self.master_strips[mix] = st
        # 4: DCAs on top, mute groups below
        grid = page()
        self.dca_strips = []
        for n in range(1, 5):
            st = Strip(self, f"dca{n}", f"DCA {n}", with_pan=False)
            st.level.param = cq.dca_level_param(n)
            st.mute.param = cq.dca_mute_param(n)
            add(grid, st, 0, n - 1)
            self.dca_strips.append(st)
        self.mg_box = _card()
        mg = QVBoxLayout(self.mg_box)
        mg.setContentsMargins(16, 12, 16, 14)
        mg.addWidget(_section("Mute groups"))
        mgrow = QHBoxLayout()
        mgrow.setSpacing(8)
        self.mute_groups = []
        for n in range(1, 5):
            b = ToggleControl(self, f"Mute group {n}", cq.mute_group_param(n))
            b.setMinimumHeight(56)
            mgrow.addWidget(b)
            self.mute_groups.append(b)
            self._register(b)
        mg.addLayout(mgrow)
        mg.addWidget(_hint("Which channels each DCA and mute group holds is set on the mixer "
                           "(CONFIG > CONTROL & NETWORK)."))
        mg.addStretch(1)
        grid.addWidget(self.mg_box, 1, 0, 1, 4)
        return self.fader_pages

    # ---- CHANNEL (the CQ app's PROCESSING page, limited to what the protocol reaches)
    def _build_channel(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)
        self.ch_buttons: dict[str, QPushButton] = {}
        pick = QWidget()
        pl = QHBoxLayout(pick)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(4)
        for src in cq.SOURCES:
            b = QPushButton(src.label)
            b.setCheckable(True)
            b.setMinimumHeight(34)
            b.clicked.connect(lambda _=False, src=src: self.select_channel(src))
            pl.addWidget(b)
            self.ch_buttons[src.key] = b
        pl.addStretch(1)
        ps = QScrollArea()
        ps.setWidget(pick)
        ps.setWidgetResizable(True)
        ps.setFrameShape(QFrame.NoFrame)
        ps.setFixedHeight(48)
        ps.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(ps)
        self.ch_title = QLabel("")
        self.ch_title.setStyleSheet(f"font-size:20px; font-weight:700; color:{theme.TEXT};")
        lay.addWidget(self.ch_title)

        cols = QHBoxLayout()
        cols.setSpacing(10)
        # left: main mix
        lw = _card()
        left = QVBoxLayout(lw)
        left.setContentsMargins(12, 10, 12, 12)
        left.addWidget(_section("Main LR"))
        self.ch_level = StripLevel(self, ACCENT)
        self.ch_pan = PanControl(self)
        self.ch_mute = ToggleControl(self, "MUTE", on_text="MUTED")
        self.ch_mute.setStyleSheet(Strip._button_qss(theme.BAD))
        self.ch_mute.setMinimumHeight(34)
        left.addWidget(self.ch_pan)
        left.addWidget(self.ch_level, 1)
        left.addWidget(self.ch_mute)
        self._register(self.ch_level, self.ch_pan, self.ch_mute)
        lw.setFixedWidth(190)
        cols.addWidget(lw)

        # middle: sends
        mw = _card()
        mid = QVBoxLayout(mw)
        mid.setContentsMargins(16, 10, 16, 12)
        mid.setSpacing(6)
        mid.addWidget(_section("Sends (monitor mixes and effects)"))
        self.ch_sends: dict[str, LevelControl] = {}
        for mix in OUT_MIXES + FX_MIXES:
            c = LevelControl(self, vertical=False, label=mix)
            mid.addWidget(c)
            self.ch_sends[mix] = c
            self._register(c)
        mid.addWidget(_hint("Whether a send is pre- or post-fader is set per output on the mixer "
                            "(CONFIG > OUTPUTS > Input Send Levels)."))
        mid.addStretch(1)
        cols.addWidget(mw, 2)

        # right: the channel's processing. Drawn but switched off until GH Studio can talk to it
        rw = _card()
        right = QVBoxLayout(rw)
        right.setContentsMargins(14, 10, 14, 12)
        right.setSpacing(5)
        for title, buttons, sliders in CHANNEL_PROCESSING:
            head = QHBoxLayout()
            head.addWidget(_section(title))
            head.addStretch(1)
            for name in buttons:
                btn = QPushButton(name)
                btn.setEnabled(False)
                btn.setStyleSheet(_btn_style())
                head.addWidget(btn)
            right.addLayout(head)
            for name, pos in sliders:
                row = QHBoxLayout()
                lab = QLabel(name)
                lab.setFixedWidth(92)
                lab.setObjectName("hint")
                bar = QSlider(Qt.Horizontal)
                bar.setRange(0, 100)
                bar.setValue(pos)
                bar.setEnabled(False)
                bar.setStyleSheet(f"QSlider::groove:horizontal {{ height:4px; border-radius:2px; background:{theme.BORDER_2}; }}"
                                  f"QSlider::sub-page:horizontal {{ background:{theme.BORDER_2}; }}"
                                  "QSlider::handle:horizontal { width:10px; margin:-3px 0; border-radius:5px; background:#3d444d; }")
                val = QLabel("--")
                val.setFixedWidth(28)
                val.setObjectName("hint")
                row.addWidget(lab)
                row.addWidget(bar, 1)
                row.addWidget(val)
                right.addLayout(row)
        right.addWidget(_hint("Not working yet. Set these on the CQ or in CQ-MixPad for now."))
        right.addStretch(1)
        rs = QScrollArea()
        rs.setWidget(rw)
        rs.setWidgetResizable(True)
        rs.setFrameShape(QFrame.NoFrame)
        rs.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        rs.setFixedWidth(340)
        cols.addWidget(rs)
        lay.addLayout(cols, 1)
        return w

    # ---- FX
    def _build_fx(self):
        """Like the CQ app's FX page: the four FX units down the left, and under the one you
        pick, each channel's own send to it, plus its send master and its return to Main LR.
        The effect type and its settings (reverb size and so on) are only on the mixer."""
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        left = _card()
        left.setFixedWidth(132)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(9, 10, 9, 10)
        ll.setSpacing(6)
        ll.addWidget(_section("FX units"))
        self.fx_unit_group = QButtonGroup(self)
        self.fx_unit_buttons = []
        self.fx_units = []          # the four FX return mutes
        for k in range(1, 5):
            box = QFrame()
            box.setObjectName("fxunit")
            bl = QVBoxLayout(box)
            bl.setContentsMargins(0, 0, 0, 0)
            bl.setSpacing(3)
            b = QPushButton(f"FX {k}")
            b.setCheckable(True)
            b.setMinimumHeight(52)
            self.fx_unit_group.addButton(b, k)
            self.fx_unit_buttons.append(b)
            bl.addWidget(b)
            mute = ToggleControl(self, "MUTE", cq.mute_param(SOURCE_BY_KEY[f"fx{k}"]), on_text="MUTED")
            mute.setStyleSheet(Strip._button_qss(theme.BAD))
            mute.setMinimumHeight(24)
            mute.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            bl.addWidget(mute)
            self._register(mute)
            self.fx_units.append(mute)
            ll.addWidget(box)
        self.fx_unit_group.idClicked.connect(self._show_fx_unit)
        ll.addStretch(1)
        self.mute_all_fx = QPushButton("Mute all FX")
        self.mute_all_fx.setCheckable(True)
        self.mute_all_fx.setMinimumHeight(36)
        self.mute_all_fx.setStyleSheet(Strip._button_qss(theme.BAD))
        self.mute_all_fx.toggled.connect(lambda on: [m.setChecked(on) for m in self.fx_units])
        ll.addWidget(self.mute_all_fx)
        lay.addWidget(left)

        right = _card()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(14, 10, 14, 12)
        rl.setSpacing(6)
        head = QHBoxLayout()
        self.fx_title = QLabel()
        self.fx_title.setStyleSheet(f"font-size:17px; font-weight:700; color:{theme.TEXT};")
        head.addWidget(self.fx_title)
        head.addStretch(1)
        h = _hint("Each channel's own amount of this effect. The effect type and its settings "
                  "are set on the mixer or in the CQ app.")
        h.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        h.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        head.addWidget(h, 1)
        rl.addLayout(head)
        self.fx_pages = QStackedWidget()
        self.send_strips: list[SendStrip] = []
        top_row = [f"ip{i}" for i in range(1, 9)] + ["st1", "st2"]
        bottom_row = [f"ip{i}" for i in range(9, 17)] + ["usb", "bt"]
        for k in range(1, 5):
            pw = QWidget()
            grid = QGridLayout(pw)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(6)
            for r, keys in enumerate((top_row, bottom_row)):
                for c, key in enumerate(keys):
                    ss = SendStrip(self, key, cq.level_param(SOURCE_BY_KEY[key], f"FX {k}"))
                    grid.addWidget(ss, r, c)
                    self.send_strips.append(ss)
                    self._register(ss.level)
            gap = QFrame()
            gap.setFixedWidth(1)
            gap.setStyleSheet(f"background:{theme.BORDER_2};")
            grid.addWidget(gap, 0, 10, 2, 1)
            master = SendStrip(self, f"m-fx{k}", cq.master_level_param(f"FX {k}"), badge=f"FX{k}", title="Send")
            ret = SendStrip(self, f"fx{k}", cq.level_param(SOURCE_BY_KEY[f"fx{k}"], "Main LR"), badge=f"FX{k}",
                            title="Return")
            master.setToolTip(f"The overall level going into FX {k}")
            ret.setToolTip(f"How much of FX {k} comes back into Main LR")
            grid.addWidget(master, 0, 11)
            grid.addWidget(ret, 1, 11)
            for ss in (master, ret):
                self.send_strips.append(ss)
                self._register(ss.level)
            for c in range(12):
                if c != 10:
                    grid.setColumnStretch(c, 1)
            self.fx_pages.addWidget(pw)
        rl.addWidget(self.fx_pages, 1)
        lay.addWidget(right, 1)
        try:
            unit = int(self.qs.value("fx_unit", 1))
        except (TypeError, ValueError):
            unit = 1
        self._show_fx_unit(unit if 1 <= unit <= 4 else 1)
        return w

    def _show_fx_unit(self, k):
        self.fx_unit_buttons[k - 1].setChecked(True)
        self.fx_pages.setCurrentIndex(k - 1)
        self.qs.setValue("fx_unit", k)
        self._refresh_fx_names()

    def _refresh_fx_names(self):
        self._refresh_mix_names()
        if not hasattr(self, "fx_unit_buttons"):
            return
        k = self.fx_pages.currentIndex() + 1
        for i, b in enumerate(self.fx_unit_buttons, 1):
            st = self.strips.get(f"fx{i}")
            name = st.label() if st else f"FX {i}"
            col = st.color() if st else ACCENT
            b.setText(f"FX {i}" if name == f"FX {i}" else f"FX {i}\n{name}")
            b.setStyleSheet(f"QPushButton {{ background:#1a1f27; border:1px solid {theme.BORDER}; border-left:4px solid {col};"
                            f" border-radius:7px; color:{theme.TEXT_2}; font-weight:700; font-size:12px;"
                            " text-align:left; padding:4px 10px; }"
                            "QPushButton:hover { background:#222833; }"
                            f"QPushButton:checked {{ background:{theme.mix('#1a1f27', col, 0.35)}; border-color:{col};"
                            " color:white; }")
        st = self.strips.get(f"fx{k}")
        name = st.label() if st else f"FX {k}"
        self.fx_title.setText(f"Sends to FX {k}" + ("" if name == f"FX {k}" else f"  ·  {name}"))
        for ss in self.send_strips:
            ss.refresh()

    # ---- SETUP (connecting, plus what has to be set on the mixer)
    def _build_config(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 4, 0)
        lay.setSpacing(10)
        self._config_lay = lay

        card = _card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 14)
        cl.addWidget(_section("Connect to the CQ-18T"))
        cl.addLayout(self._build_connect_bar())
        self.status = QLabel("Not connected")
        self.status.setStyleSheet(f"color:{theme.MUTED};")
        cl.addWidget(self.status)
        cl.addWidget(_hint("Network: plug the CQ's network port into the church router, or join the same Wi-Fi, and "
                           "type the IP address shown on the mixer (CONFIG > CONTROL & NETWORK > Network). Only one "
                           "remote connection works at a time on the network port, so close other control software "
                           "first if it won't connect. USB: with the USB cable used for recording, pick \"USB MIDI\"."))
        lay.addWidget(card)

        card = _card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 14)
        cl.addWidget(_section("Recording over USB"))
        row = QHBoxLayout()
        b = QPushButton("Audio and recording settings…")
        b.clicked.connect(self.audio_settings_requested.emit)
        row.addWidget(b)
        row.addStretch(1)
        cl.addLayout(row)
        cl.addWidget(_hint("On the mixer, CONFIG > USB / SD:  Stream Mode = Multitrack,  Sample Rate = 48 kHz or 96 kHz "
                           "(match GH Studio's settings).  Source Point decides whether tracks are recorded before or "
                           "after the mixer's processing.  Channels 1-16 are the inputs; 17-24 follow the Channel "
                           "Assignment there (default ST IN, Out 3/4, Out 5/6, Main LR)."))
        lay.addWidget(card)

        card = _card()
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 12, 16, 14)
        cl.addWidget(_section("What GH Studio can't change on the CQ"))
        grid = QGridLayout()
        grid.setVerticalSpacing(6)
        for r, (k, v) in enumerate(MIXER_ONLY_ALL):
            a = QLabel(k)
            a.setStyleSheet(f"font-weight:600; color:{theme.TEXT};")
            b = QLabel(v)
            b.setWordWrap(True)
            grid.addWidget(a, r, 0, Qt.AlignTop)
            grid.addWidget(b, r, 1)
        grid.setColumnStretch(1, 1)
        cl.addLayout(grid)
        cl.addWidget(_hint("These aren't part of Allen & Heath's published CQ remote control protocol, so use the "
                           "mixer's screen or the CQ app for them. Levels, mutes, pans, sends, FX send and return "
                           "levels, masters, DCAs, mute groups, scene recall and soft keys all work from here."))
        lay.addWidget(card)
        lay.addStretch(1)
        sa = QScrollArea()
        sa.setWidget(w)
        sa.setWidgetResizable(True)
        sa.setFrameShape(QFrame.NoFrame)
        return sa

    # ---- Sends To list
    def _build_soft_keys(self):
        """The CQ's three soft keys, always on the left like on the mixer and in the CQ app."""
        w = _card()
        w.setFixedWidth(64)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(6, 10, 6, 10)
        lay.setSpacing(8)
        t = _section("Soft")
        t.setAlignment(Qt.AlignCenter)
        lay.addWidget(t)
        self.soft_keys = [SoftKey(self, n) for n in range(1, 4)]
        for b in self.soft_keys:
            lay.addWidget(b)
        lay.addStretch(1)
        h = QLabel("Right-click to label")
        h.setWordWrap(True)
        h.setAlignment(Qt.AlignCenter)
        h.setStyleSheet(f"color:{theme.FAINT}; font-size:9.5px;")
        lay.addWidget(h)
        return w

    def _build_sends_to(self):
        w = _card()
        w.setFixedWidth(134)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(9, 10, 9, 10)
        lay.setSpacing(5)
        lay.addWidget(_section("Sends to"))
        self.mix_group = QButtonGroup(self)
        self.mix_buttons = {}
        for i, mix in enumerate(cq.MIXES):
            if mix in ("Out 1", "FX 1"):
                lay.addSpacing(6)
            b = QPushButton(mix)
            b.setCheckable(True)
            b.setMinimumHeight(32)
            b.setIcon(QIcon(theme.dot_pixmap(MIX_COLORS.get(mix, ACCENT), 8)))
            b.setStyleSheet(f"QPushButton {{ background:#1a1f27; border:1px solid {theme.BORDER}; border-radius:6px;"
                            f" text-align:left; padding:4px 8px; font-weight:600; color:{theme.TEXT_2}; }}"
                            "QPushButton:hover { background:#222833; }"
                            f"QPushButton:checked {{ background:{theme.ACCENT}; border-color:{theme.ACCENT_HI};"
                            " color:white; }")
            self.mix_group.addButton(b, i)
            self.mix_buttons[mix] = b
            lay.addWidget(b)
        self.mix_group.idClicked.connect(lambda i: self._set_mix(cq.MIXES[i]))
        lay.addStretch(1)
        lay.addWidget(_hint("Pick a mix and the faders show what each channel sends to it."))
        return w

    def _show_page(self, i):
        self.stack.setCurrentIndex(i)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        narrow = self.width() < 1200
        if narrow != getattr(self, "_narrow_bar", None):
            self._narrow_bar = narrow
            for b in self.view_buttons:
                b.setStyleSheet(theme.segmented_style(compact=True, narrow=narrow))

    def show_section(self, name):
        """"mixer" (faders, Channel and FX), "scenes" or "setup"."""
        self.section = name
        mixer = name == "mixer"
        self.sub_bar.setVisible(mixer)
        self.sends_col.setVisible(mixer)
        if mixer:
            self._show_view(max(0, self.view_group.checkedId()), save=False)
        else:
            self._show_page(0 if name == "scenes" else 4)

    def _show_view(self, i, save=True):
        """Pick a button on the row under the top bar: four fader pages, Channel or FX units."""
        self.view_group.button(i).setChecked(True)
        if i < len(FADER_PAGES):
            self.fader_pages.setCurrentIndex(i)
            self._show_page(1)
            if save:
                self.qs.setValue("fader_page", i)
        else:
            self._show_page(2 if i == 4 else 3)
        # the FX page has its own sends; the Sends To list is for the fader pages and Channel
        self.sends_col.setVisible(self.section == "mixer" and i != 5)

    def _show_fader_page(self, i, save=True):
        self._show_view(i, save)

    def _jump_to(self, name):
        self._show_view(FADER_PAGES.index(name))

    def set_input_levels(self, peaks):
        """USB input levels for the input meters, or None when the CQ isn't streaming audio."""
        for i in range(16):
            m = self.strips[f"ip{i + 1}"].level.meter
            m.set_level(None if peaks is None or i >= len(peaks) else float(peaks[i]))

    # USB channels 17-24 at the CQ's default Channel Assignment (see the USB/SD help text)
    OUT_USB = {"Main LR": (22, 23), "Out 3": (18,), "Out 4": (19,), "Out 5": (20,), "Out 6": (21,)}

    def set_output_levels(self, peaks):
        """Output meters, from the USB channels the CQ sends its outputs on; Out 1/2 and FX sends have none."""
        for key, chans in (("st1", (16, 17)),):    # ST IN, USB 17/18 by default
            m = self.strips[key].level.meter
            m.set_level(None if peaks is None or max(chans) >= len(peaks)
                        else max(float(peaks[c]) for c in chans))
        for mix, st in self.master_strips.items():
            m = st.level.meter
            chans = self.OUT_USB.get(mix)
            if m is None or not chans:
                continue
            if peaks is None or max(chans) >= len(peaks):
                m.set_level(None)
            else:
                m.set_level(max(float(peaks[c]) for c in chans))

    def _refresh_mix_names(self):
        """The Sends To list shows the names you gave the outputs."""
        for mix, b in getattr(self, "mix_buttons", {}).items():
            st = self.master_strips.get(mix)
            name = st.label() if st else mix
            b.setText(mix if name == mix else name)
            b.setToolTip(mix if name == mix else f"{mix}  ·  {name}")

    def track_color(self, channel):
        """The colour you gave the fader of this USB channel (0-15 are inputs 1-16), or None."""
        st = self.strips.get(f"ip{channel + 1}")
        return st.custom_color if st is not None else None

    def color_strips(self, keys, color):
        for k in keys:
            st = self.strips.get(k)
            if st:
                st.custom_color = valid_color(color)
                self.qs.setValue(f"strips/{k}/color", st.custom_color or "")
                st.refresh()
        self._refresh_fx_names()
        self._style_channel_buttons()
        self.strips_recolored.emit()

    def strip_changed(self, strip):
        self._refresh_fx_names()
        self._style_channel_buttons()
        self.strips_recolored.emit()
        if strip.source is not None and strip.source == self.selected:
            self.select_channel(self.selected)

    def _style_channel_buttons(self):
        for key, b in self.ch_buttons.items():
            st = self.strips[key]
            b.setText(st.label())
            col = st.color()
            b.setStyleSheet(f"QPushButton {{ background:#1a1f27; color:{theme.TEXT}; border:1px solid {theme.BORDER_2};"
                            f" border-top:3px solid {col}; border-radius:6px; padding:4px 10px; font-weight:600; }}"
                            f"QPushButton:checked {{ background:{col}; color:{theme.readable_on(col)}; }}")

    def open_channel(self, src):
        self.select_channel(src)
        if self.section != "mixer":
            self.show_section("mixer")
        self._show_view(4)

    def _set_mix(self, mix):
        self.mix = mix
        self.mix_buttons[mix].setChecked(True)
        for st in self.strips.values():
            src = st.source
            st.level.param = cq.level_param(src, mix)
            st.mute.param = cq.mute_param(src)
            st.pan.param = cq.pan_param(src) if mix == "Main LR" else None
            st.pan.setVisible(mix == "Main LR")
            if st.sel:
                st.sel.setEnabled(True)
            st.level.setEnabled(st.level.param is not None)
            if st.level.param is None:
                st.level.db.setText("n/a")
        for c in self.controls:
            if c.param is not None:
                c.show(self.conn.values.get(c.param))
        self._apply_enabled()
        if self.conn.connected:
            self.request_all()

    def select_channel(self, src):
        if src is None:
            return
        self.selected = src
        for k, st in self.strips.items():
            st.set_selected(k == src.key)
        for k, b in self.ch_buttons.items():
            b.setChecked(k == src.key)
        st = self.strips[src.key]
        self.ch_level.set_color(st.color())
        self.ch_title.setText(st.label() if st.label() == src.label else f"{st.label()}  ({src.label})")
        self.ch_level.param = cq.level_param(src, "Main LR")
        self.ch_pan.param = cq.pan_param(src)
        self.ch_mute.param = cq.mute_param(src)
        for mix, c in self.ch_sends.items():
            c.param = cq.level_param(src, mix)
            c.setVisible(c.param is not None)
        for c in [self.ch_level, self.ch_pan, self.ch_mute, *self.ch_sends.values()]:
            if c.param is not None:
                c.show(self.conn.values.get(c.param))
        if self.conn.connected:
            self.conn.request([c.param for c in [self.ch_level, self.ch_pan, self.ch_mute, *self.ch_sends.values()]
                               if c.param is not None])

    def update_names(self):
        """Inputs you haven't named here show the recording track's name."""
        names = self.track_names() or {}
        for i in range(16):
            st = self.strips[f"ip{i + 1}"]
            st.track_name = names.get(i)
            st.refresh()
        self._refresh_fx_names()
        self._style_channel_buttons()
        self.select_channel(self.selected)

    def _all_params(self):
        """Everything shown here, plus every output's levels and mutes, so
        switching outputs (here or on a phone) shows the desk's values at once."""
        params = {c.param for c in self.controls if c.param is not None}
        for mix in cq.MIXES:
            params.add(cq.master_level_param(mix))
            mm = cq.master_mute_param(mix)
            if mm is not None:
                params.add(mm)
            for src in cq.SOURCES:
                p = cq.level_param(src, mix)
                if p is not None:
                    params.add(p)
        for src in cq.SOURCES:
            params.add(cq.mute_param(src))
            params.add(cq.pan_param(src))
        return sorted(params)

    def add_setup_card(self, card):
        """Put another card on the Setup page, under "Connect to the CQ-18T"."""
        self._config_lay.insertWidget(1, card)

    def request_all(self):
        if self.conn.connected:
            params = self._all_params()
            self.conn.sync_params = params      # keep reading these in the background
            self.conn.request(params)

    # ------------------------------------------------------------------ connection
    def _how_changed(self, i):
        net = i == 0
        self.ip.setVisible(net)
        self.midi_port.setVisible(not net)
        if not net:
            self.midi_port.clear()
            ins, outs = cq.list_midi_ports()
            if not outs:
                self.midi_port.addItem("No MIDI ports found")
            for n in outs:
                self.midi_port.addItem(n)
            for k, n in enumerate(outs):
                if "cq" in n.lower() or "allen" in n.lower():
                    self.midi_port.setCurrentIndex(k)

    def _toggle_connect(self):
        if self.conn.connected:
            self.conn.disconnect()
            return
        if self.how.currentIndex() == 0:
            ip = self.ip.text().strip()
            if not ip:
                QMessageBox.information(self, "Mixer", "Type the mixer's IP address. On the CQ it's under "
                                        "CONFIG > CONTROL & NETWORK > Network.")
                return
            self.qs.setValue("cq_ip", ip)
            self.qs.setValue("cq_how", 0)
            self.status.setText(f"Connecting to {ip}…")
            self.conn.connect_tcp(ip)
        else:
            port = self.midi_port.currentText()
            if not port or port.startswith("No MIDI"):
                return
            self.qs.setValue("cq_how", 1)
            self.qs.setValue("cq_midi", port)
            self.status.setText(f"Connecting to {port}…")
            self.conn.connect_midi(port)

    def auto_connect(self):
        """Reconnect the way it was connected last time (network IP or USB MIDI port)."""
        if self.conn.connected:
            return
        how = str(self.qs.value("cq_how", "0"))   # older versions only saved the IP
        if how == "0" and self.ip.text().strip():
            self.how.setCurrentIndex(0)
            self._toggle_connect()
        elif how == "1":
            self.how.setCurrentIndex(1)     # fills the port list
            i = self.midi_port.findText(str(self.qs.value("cq_midi", "")))
            if i >= 0:
                self.midi_port.setCurrentIndex(i)
                self._toggle_connect()

    def _on_status(self, ok, msg):
        self.status.setText(msg)
        self.status.setStyleSheet(f"color:{theme.GOOD if ok else theme.WARN};")
        self.connect_btn.setText("Disconnect" if ok else "Connect")
        if ok:
            where = self.ip.text().strip() if self.how.currentIndex() == 0 else "USB MIDI"
            self.connection_changed.emit(True, f"CQ-18T · {where}")
        else:
            self.connection_changed.emit(False, "Mixer not connected")
        self._set_enabled(ok)
        if ok:
            self.request_all()

    def _set_enabled(self, on):
        self._connected_ui = on
        self._apply_enabled()

    def _apply_enabled(self):
        on = getattr(self, "_connected_ui", False)
        for c in self.controls:
            c.setEnabled(on and c.param is not None)
        for b in self.scene_quick + self.soft_keys + [self.refresh_btn, self.scene_btn, self.mute_all_fx]:
            b.setEnabled(on)

    def _on_update(self, param, value):
        for c in self.controls:
            if c.param == param:
                c.show(value)

    def send(self, param, value, origin=None):
        if self.conn.connected:
            self.conn.set(param, value)
            # keep other controls bound to the same parameter in step (e.g. Fader page and Channel page)
            for c in self.controls:
                if c.param == param and c is not origin:
                    c.show(value)

    def _recall_scene(self, n):
        r = QMessageBox.question(self, "Recall scene",
                                 f"Recall scene {n} on the mixer? This changes the live sound straight away.")
        if r == QMessageBox.Yes:
            self.conn.recall_scene(n)
            self.status.setText(f"Recalled scene {n}")
            QTimer.singleShot(500, self.request_all)   # the desk changes many settings: read them back

    def _soft_key(self, n, pressed):
        if self.conn.connected:
            self.conn.send_raw(cq.soft_key_bytes(n, pressed))

    def shutdown(self):
        self.conn.disconnect()
