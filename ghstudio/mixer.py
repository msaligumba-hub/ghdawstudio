"""Mixer tab: control the CQ-18T from the laptop.

The layout follows the CQ app's pages (Home, Fader, Channel, FX, Config, with a
"Sends To" column on the right) in GH Studio's own design. The Fader page shows
faders in two rows of 8 (inputs 1-8 over 9-16) with no scrolling; each can have your own name and colour, kept on this
laptop (the CQ's own channel names and colours can't be set remotely). Only what
Allen & Heath's CQ MIDI Protocol V1.2 exposes is wired up; everything else is
shown as "set on the mixer" so nobody is misled.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QObject, QSettings, QTimer, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QFontMetrics, QPixmap, QIcon
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
                               QPushButton, QComboBox, QSlider, QToolButton, QFrame, QSpinBox,
                               QMessageBox, QSizePolicy, QStackedWidget, QButtonGroup, QScrollArea,
                               QMenu, QInputDialog, QColorDialog)

from . import cqcontrol as cq

ACCENT = "#4aa3ff"
MUTE_RED = "#d83a3a"
PANEL = "#262a30"
DARK = "#1c1f23"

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
    return ("QToolButton, QPushButton { background:#33373e; color:#d6dade; border:1px solid #444a52;"
            " border-radius:4px; padding:4px 8px; }"
            f"QToolButton:checked, QPushButton:checked {{ background:{on_color}; color:white; border-color:{on_color}; }}"
            "QToolButton:disabled, QPushButton:disabled { color:#666b72; }")


def _section(title: str) -> QLabel:
    lab = QLabel(title)
    lab.setStyleSheet("color:#9fb4c8; font-weight:bold; padding:6px 0 2px 0;")
    return lab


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
        self.setMinimumWidth(50)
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
        r = 10 if small else 13           # handle radius
        top, bottom = r + 4, r + 4
        scale_w = 24 if small else 34
        track_x = scale_w + 8 + r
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
        col = QColor(self.color) if enabled else QColor("#5b636e")
        f = p.font()
        small = self._small()
        f.setPointSizeF(7.5 if small else 8.5)
        p.setFont(f)
        # scale
        for mark in (SCALE_MARKS_NARROW if small else SCALE_MARKS):
            y = self._y(db_to_pos(mark))
            p.setPen(QColor("#c9d1d9") if enabled else QColor("#6b737d"))
            text = "-∞" if mark is None else str(mark)
            p.drawText(QRectF(0, y - 8, scale_w - 4, 16), Qt.AlignRight | Qt.AlignVCenter, text)
            p.setPen(QPen(QColor("#8b949e"), 1))
            p.drawLine(QPointF(scale_w - 2, y), QPointF(scale_w + 4, y))
        # track
        y_top, y_bot = self._y(1000), self._y(0)
        y_val = self._y(self._value)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#3a414b"))
        p.drawRoundedRect(QRectF(track_x - 3, y_top - 2, 6, y_bot - y_top + 4), 3, 3)
        fill = QColor(col)
        fill.setAlpha(200 if enabled else 120)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(track_x - 3, y_val, 6, y_bot - y_val + 2), 3, 3)
        # handle
        p.setBrush(col)
        p.setPen(QPen(QColor(0, 0, 0, 90), 1))
        p.drawEllipse(QPointF(track_x, y_val), r, r)
        p.setPen(QPen(QColor(255, 255, 255, 160), 1))
        p.drawLine(QPointF(track_x - r + 3, y_val), QPointF(track_x + r - 3, y_val))
        p.end()


class StripLevel(QWidget, Control):
    """The dB readout and fader of a strip."""

    def __init__(self, page, color, param=None):
        super().__init__()
        self.page = page
        self.param = param
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        self.db = QLabel("–")
        self.db.setAlignment(Qt.AlignCenter)
        lay.addWidget(self.db)
        self.fader = Fader(color)
        self.fader.valueChanged.connect(self._moved)
        lay.addWidget(self.fader, 1)
        self.set_color(color)

    # the Channel page and Sends To code use .slider like LevelControl
    @property
    def slider(self):
        return self.fader

    def set_color(self, color):
        self.fader.set_color(color)
        self.db.setStyleSheet(f"color:{color}; font-size:13px; font-weight:bold; font-family:Consolas, monospace;")

    def _moved(self, pos):
        db = pos_to_db(pos)
        self.db.setText(fmt_db(db).replace("+", "") if db is not None else "-∞")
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
            self.db.setText("-∞" if db is None else fmt_db(db).replace("+", ""))
        self.fader.blockSignals(False)


class Strip(QFrame):
    """One fader card: your name and colour, the channel it is, dB, (pan), fader, mute.
    Click the name to open the channel on the CHANNEL page; right-click (or the ✎ button)
    to rename or colour it."""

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
        lay.setContentsMargins(5, 3, 5, 5)
        lay.setSpacing(2)
        self.band = QFrame()
        self.band.setFixedHeight(4)
        lay.addWidget(self.band)
        self.name = QPushButton()
        self.name.setFlat(True)
        self.name.setCursor(Qt.PointingHandCursor)
        self.name.setToolTip("Click to open this channel. Right-click to rename or colour it.")
        self.name.clicked.connect(lambda: page.open_channel(self.source) if self.source else None)
        self.name.setContextMenuPolicy(Qt.CustomContextMenu)
        self.name.customContextMenuRequested.connect(lambda pos: self.menu(self.name.mapToGlobal(pos)))
        lay.addWidget(self.name)
        sub = QHBoxLayout()
        sub.setSpacing(2)
        self.sub = QLabel(default_label)
        self.sub.setAlignment(Qt.AlignCenter)
        self.sub.setStyleSheet("color:#8b949e; font-size:11px;")
        sub.addWidget(self.sub, 1)
        self.edit_btn = QToolButton()
        self.edit_btn.setText("✎")
        self.edit_btn.setAutoRaise(True)
        self.edit_btn.setToolTip("Rename or colour this fader")
        self.edit_btn.setStyleSheet("QToolButton { color:#8b949e; border:0; } QToolButton:hover { color:white; }")
        self.edit_btn.clicked.connect(lambda: self.menu(self.edit_btn.mapToGlobal(self.edit_btn.rect().bottomLeft())))
        sub.addWidget(self.edit_btn)
        lay.addLayout(sub)
        self.pan = PanControl(page) if with_pan else None
        if self.pan:
            lay.addWidget(self.pan)
        self.level = StripLevel(page, self.color())
        lay.addWidget(self.level, 1)
        self.mute = ToggleControl(page, "MUTE", on_text="MUTED") if mute else None
        if self.mute:
 
            self.mute.setMinimumHeight(28)
            lay.addWidget(self.mute)
        else:
            lay.addSpacing(28)          # keep faders level with the strips that have a mute
        self.set_narrow(True)

    def controls(self):
        return [c for c in (self.pan, self.level, self.mute) if c is not None]

    def color(self) -> str:
        return self.custom_color or type_color(self.key)

    def label(self) -> str:
        return display_name(self.custom_name, self.track_name, self.default_label)

    def set_narrow(self, on):
        """Strips share the width of the page; `on` only shrinks the name a little."""
        self.narrow = on
        self.setMinimumWidth(72)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.refresh()

    def _fit_name(self):
        fm = QFontMetrics(self.name.font())
        self.name.setText(fm.elidedText(self.label(), Qt.ElideRight, max(40, self.width() - 16)))
        self.name.setToolTip(f"{self.label()}  ({self.default_label})\n"
                             "Click to open this channel. Right-click to rename or colour it.")

    def refresh(self):
        text = self.label()
        self.name.setStyleSheet("QPushButton { color:#f0f3f6; font-weight:bold; font-size:%dpx; border:0;"
                                " text-align:center; }" % (13 if self.narrow else 15))
        self.sub.setText(self.default_label if text != self.default_label else " ")
        self._fit_name()
        col = self.color()
        self.band.setStyleSheet(f"background:{col}; border-radius:2px;")
        self.level.set_color(col)
        self.set_selected(self.selected)

    def set_selected(self, on):
        self.selected = on
        border = self.color() if on else "#3a414b"
        self.setStyleSheet(f"#strip {{ background:#22272e; border:{2 if on else 1}px solid {border};"
                           " border-radius:10px; }")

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
        self._fit_name()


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


class MixerPage(QWidget):
    PAGES = ["HOME", "FADER", "CHANNEL", "FX", "CONFIG"]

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

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)
        outer.setSpacing(6)
        outer.addLayout(self._build_connect_bar())

        # page buttons
        nav = QHBoxLayout()
        nav.setSpacing(2)
        self.page_group = QButtonGroup(self)
        self.page_group.setExclusive(True)
        for i, name in enumerate(self.PAGES):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setMinimumHeight(40)
            b.setStyleSheet("QPushButton { background:#2b2f36; color:#d6dade; border:0; font-size:14px;"
                            " letter-spacing:1px; }"
                            f"QPushButton:checked {{ background:{DARK}; color:{ACCENT}; border-bottom:3px solid {ACCENT}; }}")
            self.page_group.addButton(b, i)
            nav.addWidget(b, 1)
        self.page_group.idClicked.connect(self._show_page)
        outer.addLayout(nav)

        body = QHBoxLayout()
        body.setSpacing(6)
        self.stack = QStackedWidget()
        self.stack.addWidget(self._build_home())
        self.stack.addWidget(self._build_fader())
        self.stack.addWidget(self._build_channel())
        self.stack.addWidget(self._build_fx())
        self.stack.addWidget(self._build_config())
        body.addWidget(self.stack, 1)
        body.addWidget(self._build_sends_to())
        outer.addLayout(body, 1)

        self.note = QLabel("Changes here change the live sound straight away. "
                           "Moving a fader on the CQ or in the CQ app updates this page.")
        self.note.setStyleSheet("color:#9aa0a6;")
        outer.addWidget(self.note)

        self.page_group.button(1).setChecked(True)
        self._show_page(1)
        self._how_changed(0)
        self._style_channel_buttons()
        self._set_mix("Main LR")
        self.select_channel(self.selected)
        self._set_enabled(False)

    # ------------------------------------------------------------------ building
    def _build_connect_bar(self):
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Connect by"))
        self.how = QComboBox()
        self.how.addItems(["Network (Wi-Fi / Ethernet)", "USB MIDI"])
        self.how.currentIndexChanged.connect(self._how_changed)
        bar.addWidget(self.how)
        self.ip = QLineEdit(self.qs.value("cq_ip", ""))
        self.ip.setPlaceholderText("Mixer IP address, e.g. 192.168.1.70")
        self.ip.setFixedWidth(230)
        bar.addWidget(self.ip)
        self.midi_port = QComboBox()
        self.midi_port.setMinimumWidth(220)
        bar.addWidget(self.midi_port)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.clicked.connect(self._toggle_connect)
        bar.addWidget(self.connect_btn)
        self.refresh_btn = QPushButton("Read from mixer")
        self.refresh_btn.setToolTip("Ask the mixer for its current faders, mutes, pans and sends")
        self.refresh_btn.clicked.connect(self.request_all)
        bar.addWidget(self.refresh_btn)
        self.status = QLabel("Not connected")
        self.status.setStyleSheet("color:#9aa0a6; padding-left:8px;")
        bar.addWidget(self.status, 1)
        return bar

    def _register(self, *ctrls):
        self.controls.extend(ctrls)

    # ---- HOME
    def _build_home(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_section("Scenes"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Scene"))
        self.scene = QSpinBox()
        self.scene.setRange(1, 100)
        row.addWidget(self.scene)
        self.scene_btn = QPushButton("Recall scene")
        self.scene_btn.setStyleSheet(_btn_style())
        self.scene_btn.clicked.connect(lambda: self._recall_scene(self.scene.value()))
        row.addWidget(self.scene_btn)
        row.addStretch(1)
        lay.addLayout(row)
        grid = QGridLayout()
        self.scene_quick = []
        for n in range(1, 11):
            b = QPushButton(f"Scene {n}")
            b.setMinimumHeight(44)
            b.setStyleSheet(_btn_style())
            b.clicked.connect(lambda _=False, n=n: self._recall_scene(n))
            grid.addWidget(b, (n - 1) // 5, (n - 1) % 5)
            self.scene_quick.append(b)
        lay.addLayout(grid)
        hint = QLabel("Recall only. Save and name scenes on the mixer or in the CQ app.")
        hint.setStyleSheet("color:#9aa0a6;")
        lay.addWidget(hint)

        lay.addWidget(_section("Soft keys"))
        row = QHBoxLayout()
        self.soft_keys = []
        for n in range(1, 4):
            b = QPushButton(f"Soft key {n}")
            b.setMinimumHeight(44)
            b.setStyleSheet(_btn_style())
            b.pressed.connect(lambda n=n: self._soft_key(n, True))
            b.released.connect(lambda n=n: self._soft_key(n, False))
            row.addWidget(b)
            self.soft_keys.append(b)
        row.addStretch(1)
        lay.addLayout(row)
        hint = QLabel("Each key does whatever it's assigned to on the mixer (CONFIG > CONTROL & NETWORK > Soft Controls).")
        hint.setStyleSheet("color:#9aa0a6;")
        lay.addWidget(hint)

        lay.addWidget(_section("Recording"))
        rec = QLabel("Multitrack recording to this laptop is on the Record & Play tab: every CQ input arrives "
                     "over USB as its own track. The mixer's own SD card recorder can't be started from here.")
        rec.setWordWrap(True)
        rec.setStyleSheet("color:#c8ccd0;")
        lay.addWidget(rec)
        lay.addStretch(1)
        return w

    # ---- FADER
    def _build_fader(self):
        """Faders in two rows of 8 that fit the window without scrolling. Inputs 1-8 sit
        on top and 9-16 below; the other faders are on their own pages of the same layout."""
        w = QWidget()
        outer = QVBoxLayout(w)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(4)

        top = QHBoxLayout()
        top.setSpacing(4)
        self.fader_pages = QStackedWidget()
        self.fader_page_group = QButtonGroup(self)
        self.fader_page_group.setExclusive(True)
        for i, name in enumerate(FADER_PAGES):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setMinimumHeight(30)
            b.setStyleSheet(_btn_style())
            self.fader_page_group.addButton(b, i)
            top.addWidget(b)
        self.fader_page_group.idClicked.connect(self._show_fader_page)
        tip = QLabel("Right-click a fader's name (or press ✎) to rename or colour it.")
        tip.setStyleSheet("color:#9aa0a6; padding-left:8px;")
        top.addWidget(tip, 1)
        outer.addLayout(top)
        outer.addWidget(self.fader_pages, 1)

        self.strips: dict[str, Strip] = {}
        self.all_strips: list[Strip] = []

        def page():
            pw = QWidget()
            grid = QGridLayout(pw)
            grid.setContentsMargins(0, 0, 0, 0)
            grid.setSpacing(5)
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
        self.mg_box = QWidget()
        mg = QVBoxLayout(self.mg_box)
        mg.setContentsMargins(0, 0, 0, 0)
        mg.addWidget(_section("Mute groups"))
        mgrow = QHBoxLayout()
        self.mute_groups = []
        for n in range(1, 5):
            b = ToggleControl(self, f"MGrp {n}", cq.mute_group_param(n))
            b.setMinimumHeight(56)
            mgrow.addWidget(b)
            self.mute_groups.append(b)
            self._register(b)
        mg.addLayout(mgrow)
        note = QLabel("Which channels each DCA and mute group holds is set on the mixer "
                      "(CONFIG > CONTROL & NETWORK).")
        note.setWordWrap(True)
        note.setStyleSheet("color:#9aa0a6;")
        mg.addWidget(note)
        mg.addStretch(1)
        grid.addWidget(self.mg_box, 1, 0, 1, 4)

        last = self.qs.value("fader_page", 0)
        try:
            last = int(last)
        except (TypeError, ValueError):
            last = 0
        self._show_fader_page(last if 0 <= last < len(FADER_PAGES) else 0, save=False)
        return w

    # ---- CHANNEL (the CQ app's PROCESSING page, limited to what the protocol reaches)
    def _build_channel(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        self.ch_buttons: dict[str, QPushButton] = {}
        pick = QWidget()
        pl = QHBoxLayout(pick)
        pl.setContentsMargins(0, 0, 0, 0)
        pl.setSpacing(3)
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
        ps.setFixedHeight(52)
        ps.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        lay.addWidget(ps)
        self.ch_title = QLabel("")
        self.ch_title.setStyleSheet("font-size:18px; font-weight:bold;")
        lay.addWidget(self.ch_title)

        cols = QHBoxLayout()
        # left: main mix
        left = QVBoxLayout()
        left.addWidget(_section("Main LR"))
        self.ch_level = StripLevel(self, ACCENT)
        self.ch_pan = PanControl(self)
        self.ch_mute = ToggleControl(self)
        left.addWidget(self.ch_pan)
        left.addWidget(self.ch_level, 1)
        left.addWidget(self.ch_mute)
        self._register(self.ch_level, self.ch_pan, self.ch_mute)
        lw = QFrame()
        lw.setLayout(left)
        lw.setFixedWidth(180)
        lw.setStyleSheet(f"QFrame {{ background:{PANEL}; border-radius:6px; }}")
        cols.addWidget(lw)

        # middle: sends
        mid = QVBoxLayout()
        mid.addWidget(_section("Sends (monitor mixes and effects)"))
        self.ch_sends: dict[str, LevelControl] = {}
        for mix in OUT_MIXES + FX_MIXES:
            c = LevelControl(self, vertical=False, label=mix)
            mid.addWidget(c)
            self.ch_sends[mix] = c
            self._register(c)
        hint = QLabel("Whether a send is pre- or post-fader is set per output on the mixer "
                      "(CONFIG > OUTPUTS > Input Send Levels).")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9aa0a6;")
        mid.addWidget(hint)
        mid.addStretch(1)
        mw = QFrame()
        mw.setLayout(mid)
        mw.setStyleSheet(f"QFrame {{ background:{PANEL}; border-radius:6px; }}")
        cols.addWidget(mw, 2)

        # right: what has to be done on the desk
        right = QVBoxLayout()
        right.addWidget(_section("Set on the mixer"))
        for name in ["Gain", "48V", "Polarity", "HPF", "Gate", "PEQ", "Compressor"]:
            b = QPushButton(name)
            b.setEnabled(False)
            b.setMinimumHeight(34)
            b.setStyleSheet(_btn_style())
            right.addWidget(b)
        why = QLabel("Allen & Heath's remote control protocol doesn't include these, so set them on the "
                     "CQ or in the CQ app.")
        why.setWordWrap(True)
        why.setStyleSheet("color:#9aa0a6;")
        right.addWidget(why)
        right.addStretch(1)
        rw = QFrame()
        rw.setLayout(right)
        rw.setFixedWidth(220)
        rw.setStyleSheet(f"QFrame {{ background:{PANEL}; border-radius:6px; }}")
        cols.addWidget(rw)
        lay.addLayout(cols, 1)
        return w

    # ---- FX
    def _build_fx(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        row = QHBoxLayout()
        self.fx_units = []
        for k in range(1, 5):
            box = QFrame()
            box.setStyleSheet(f"QFrame {{ background:{PANEL}; border-radius:6px; }}")
            bl = QVBoxLayout(box)
            t = QLabel(f"FX unit {k}")
            t.setStyleSheet("font-size:16px; font-weight:bold;")
            bl.addWidget(t)
            cols = QHBoxLayout()
            send = QVBoxLayout()
            send.addWidget(QLabel("Send level"))
            sc = LevelControl(self, cq.master_level_param(f"FX {k}"))
            send.addWidget(sc, 1)
            ret = QVBoxLayout()
            ret.addWidget(QLabel("Level to LR"))
            rc = LevelControl(self, cq.level_param(SOURCE_BY_KEY[f"fx{k}"], "Main LR"))
            ret.addWidget(rc, 1)
            cols.addLayout(send)
            cols.addLayout(ret)
            bl.addLayout(cols, 1)
            mute = ToggleControl(self, "MUTE", cq.mute_param(SOURCE_BY_KEY[f"fx{k}"]))
            bl.addWidget(mute)
            self._register(sc, rc, mute)
            self.fx_units.append(mute)
            row.addWidget(box)
        lay.addLayout(row, 1)
        bottom = QHBoxLayout()
        self.mute_all_fx = QPushButton("Mute all FX")
        self.mute_all_fx.setCheckable(True)
        self.mute_all_fx.setMinimumHeight(40)
        self.mute_all_fx.setStyleSheet(_btn_style(MUTE_RED))
        self.mute_all_fx.toggled.connect(lambda on: [m.setChecked(on) for m in self.fx_units])
        bottom.addWidget(self.mute_all_fx)
        hint = QLabel("Choose which channels go to each effect with the FX buttons in the Sends To column. "
                      "The effect type and its settings are set on the mixer or in the CQ app.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9aa0a6;")
        bottom.addWidget(hint, 1)
        lay.addLayout(bottom)
        return w

    # ---- CONFIG
    def _build_config(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.addWidget(_section("Connecting this laptop to the CQ"))
        t = QLabel("Network: plug the CQ's network port into the church router, or join the same Wi-Fi, and type "
                   "the IP address shown on the mixer (CONFIG > CONTROL & NETWORK > Network) in the bar above. "
                   "Only one remote connection works at a time on the network port, so close other "
                   "control software first if it won't connect.\n\n"
                   "USB: with the USB cable used for recording, pick \"USB MIDI\" above.")
        t.setWordWrap(True)
        lay.addWidget(t)
        lay.addWidget(_section("Settings for multitrack recording (set on the mixer)"))
        t = QLabel("CONFIG > USB / SD:  Stream Mode = Multitrack,  Sample Rate = 48 kHz or 96 kHz (match GH Studio's "
                   "Settings).  Source Point decides whether tracks are recorded before or after the mixer's "
                   "processing.  Channels 1-16 are the inputs; 17-24 follow the Channel Assignment there "
                   "(default ST IN, Out 3/4, Out 5/6, Main LR).")
        t.setWordWrap(True)
        lay.addWidget(t)
        lay.addWidget(_section("What GH Studio can't change on the CQ"))
        grid = QGridLayout()
        for r, (k, v) in enumerate(MIXER_ONLY_ALL):
            a = QLabel(k)
            a.setStyleSheet("font-weight:bold;")
            b = QLabel(v)
            b.setWordWrap(True)
            grid.addWidget(a, r, 0, Qt.AlignTop)
            grid.addWidget(b, r, 1)
        grid.setColumnStretch(1, 1)
        lay.addLayout(grid)
        t = QLabel("These aren't part of Allen & Heath's published CQ remote control protocol, so use the "
                   "mixer's screen or the CQ app for them. Levels, mutes, pans, sends, FX send and return "
                   "levels, masters, DCAs, mute groups, scene recall and soft keys all work from here.")
        t.setWordWrap(True)
        t.setStyleSheet("color:#9aa0a6;")
        lay.addWidget(t)
        lay.addStretch(1)
        sa = QScrollArea()
        sa.setWidget(w)
        sa.setWidgetResizable(True)
        return sa

    # ---- Sends To column
    def _build_sends_to(self):
        w = QFrame()
        w.setFixedWidth(118)
        w.setStyleSheet(f"QFrame {{ background:{PANEL}; border-radius:6px; }}")
        lay = QVBoxLayout(w)
        lay.setSpacing(4)
        t = QLabel("Sends To")
        t.setAlignment(Qt.AlignCenter)
        t.setStyleSheet(f"color:{ACCENT}; font-weight:bold;")
        lay.addWidget(t)
        self.mix_group = QButtonGroup(self)
        self.mix_buttons = {}
        for i, mix in enumerate(cq.MIXES):
            if mix in ("Out 1", "FX 1"):
                lay.addSpacing(10)
            b = QPushButton(mix)
            b.setCheckable(True)
            b.setMinimumHeight(34)
            b.setStyleSheet(_btn_style())
            self.mix_group.addButton(b, i)
            self.mix_buttons[mix] = b
            lay.addWidget(b)
        self.mix_group.idClicked.connect(lambda i: self._set_mix(cq.MIXES[i]))
        lay.addStretch(1)
        hint = QLabel("Pick a mix and the faders show what each channel sends to it.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color:#9aa0a6; font-size:11px;")
        lay.addWidget(hint)
        return w

    # ------------------------------------------------------------------ behaviour
    def _show_page(self, i):
        self.stack.setCurrentIndex(i)

    def _show_fader_page(self, i, save=True):
        self.fader_pages.setCurrentIndex(i)
        self.fader_page_group.button(i).setChecked(True)
        if save:
            self.qs.setValue("fader_page", i)

    def _jump_to(self, name):
        self._show_fader_page(FADER_PAGES.index(name))

    def color_strips(self, keys, color):
        for k in keys:
            st = self.strips.get(k)
            if st:
                st.custom_color = valid_color(color)
                self.qs.setValue(f"strips/{k}/color", st.custom_color or "")
                st.refresh()
        self._style_channel_buttons()

    def strip_changed(self, strip):
        self._style_channel_buttons()
        if strip.source is not None and strip.source == self.selected:
            self.select_channel(self.selected)

    def _style_channel_buttons(self):
        for key, b in self.ch_buttons.items():
            st = self.strips[key]
            b.setText(st.label())
            col = st.color()
            b.setStyleSheet("QPushButton { background:#2b3038; color:#e6edf3; border:1px solid #444c56;"
                            f" border-top:3px solid {col}; border-radius:4px; padding:4px 10px; }}"
                            f"QPushButton:checked {{ background:{col}; color:#111418; font-weight:bold; }}")

    def open_channel(self, src):
        self.select_channel(src)
        self.page_group.button(2).setChecked(True)
        self._show_page(2)

    def _set_mix(self, mix):
        self.mix = mix
        self.mix_buttons[mix].setChecked(True)
        for st in self.strips.values():
            src = st.source
            st.level.param = cq.level_param(src, mix)
            st.mute.param = cq.mute_param(src)
            st.pan.param = cq.pan_param(src) if mix == "Main LR" else None
            st.pan.setVisible(mix == "Main LR")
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
        self._style_channel_buttons()
        self.select_channel(self.selected)

    def _all_params(self):
        params = {c.param for c in self.controls if c.param is not None}
        return sorted(params)

    def request_all(self):
        if self.conn.connected:
            self.conn.request(self._all_params())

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
            self.status.setText(f"Connecting to {ip}…")
            self.conn.connect_tcp(ip)
        else:
            port = self.midi_port.currentText()
            if not port or port.startswith("No MIDI"):
                return
            self.status.setText(f"Connecting to {port}…")
            self.conn.connect_midi(port)

    def _on_status(self, ok, msg):
        self.status.setText(msg)
        self.status.setStyleSheet(f"color:{'#7bc46a' if ok else '#e0b03f'}; padding-left:8px;")
        self.connect_btn.setText("Disconnect" if ok else "Connect")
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
