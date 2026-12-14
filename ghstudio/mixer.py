"""Mixer tab: control the CQ-18T from the laptop.

The layout follows the CQ app's pages (Home, Fader, Channel, FX, Config, with a
"Sends To" column on the right) in GH Studio's own design. Only what
Allen & Heath's CQ MIDI Protocol V1.2 exposes is wired up; everything else is
shown as "set on the mixer" so nobody is misled.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QObject, QSettings, QTimer
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
                               QPushButton, QComboBox, QSlider, QToolButton, QFrame, QSpinBox,
                               QMessageBox, QSizePolicy, QStackedWidget, QButtonGroup, QScrollArea)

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

    def __init__(self, page, text="MUTE", param=None, color=MUTE_RED):
        super().__init__()
        self.page = page
        self.param = param
        self.setText(text)
        self.setCheckable(True)
        self.setMinimumHeight(30)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.setStyleSheet(_btn_style(color))
        self.toggled.connect(self._toggled)

    def _toggled(self, on):
        if self.param is not None:
            self.page.send(self.param, cq.mute_value(on), self)

    def show(self, value):
        self.blockSignals(True)
        self.setChecked(bool(value and value & 1))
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


# ======================================================================= channel strip
class Strip(QFrame):
    """Name, pan (Main LR), mute, fader. Clicking the name selects the channel."""

    def __init__(self, page, title, source=None, with_pan=True, mute=True, color="#2a2e35"):
        super().__init__()
        self.page = page
        self.source = source
        self.setObjectName("strip")
        self.base_color = color
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumWidth(84)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(5)
        self.name = QPushButton(title)
        self.name.setFlat(True)
        self.name.setMinimumHeight(36)
        self.name.setStyleSheet("QPushButton { color:#e8eaed; font-weight:bold; border:0; }")
        self.name.clicked.connect(lambda: page.select_channel(self.source) if self.source else None)
        lay.addWidget(self.name)
        self.pan = PanControl(page) if with_pan else None
        if self.pan:
            lay.addWidget(self.pan)
        self.level = LevelControl(page)
        lay.addWidget(self.level, 1)
        self.mute = ToggleControl(page) if mute else None
        if self.mute:
            lay.addWidget(self.mute)
        self.set_selected(False)

    def controls(self):
        return [c for c in (self.pan, self.level, self.mute) if c is not None]

    def set_selected(self, on):
        border = ACCENT if on else "#16181b"
        self.setStyleSheet(f"#strip {{ background:{self.base_color}; border:2px solid {border}; border-radius:6px; }}")


# ======================================================================= the page
SOURCE_BY_KEY = {s.key: s for s in cq.SOURCES}
BANKS = [
    ("Inputs 1-8", [f"ip{i}" for i in range(1, 9)]),
    ("Inputs 9-16", [f"ip{i}" for i in range(9, 17)]),
    ("ST / USB / BT", ["st1", "st2", "usb", "bt"]),
    ("FX returns", ["fx1", "fx2", "fx3", "fx4"]),
    ("Outputs", []),
    ("DCAs", []),
]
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
        self._show_bank(0)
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
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)

        left = QVBoxLayout()
        left.setSpacing(4)
        self.bank_group = QButtonGroup(self)
        for i, (name, _) in enumerate(BANKS):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setMinimumSize(120, 40)
            b.setStyleSheet(_btn_style())
            self.bank_group.addButton(b, i)
            left.addWidget(b)
        self.bank_group.idClicked.connect(self._show_bank)
        left.addStretch(1)
        lay.addLayout(left)

        self.strip_area = QWidget()
        sl = QHBoxLayout(self.strip_area)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(4)
        self.strips: dict[str, Strip] = {}
        for s in cq.SOURCES:
            color = "#2b2f37" if s.key.startswith("ip") else ("#2c3330" if s.key.startswith("fx") else "#2f2c36")
            st = Strip(self, s.label, source=s, color=color)
            sl.addWidget(st)
            self.strips[s.key] = st
            self._register(*st.controls())
        self.master_strips: dict[str, Strip] = {}
        for mix in ["Main LR"] + OUT_MIXES + FX_MIXES:
            st = Strip(self, mix, with_pan=False, mute=cq.master_mute_param(mix) is not None, color="#35302a")
            st.level.param = cq.master_level_param(mix)
            if st.mute:
                st.mute.param = cq.master_mute_param(mix)
            st.setMinimumWidth(70)
            sl.addWidget(st)
            self.master_strips[mix] = st
            self._register(*st.controls())
        self.dca_strips = []
        for n in range(1, 5):
            st = Strip(self, f"DCA {n}", with_pan=False, color="#2d2a35")
            st.level.param = cq.dca_level_param(n)
            st.mute.param = cq.dca_mute_param(n)
            sl.addWidget(st)
            self.dca_strips.append(st)
            self._register(*st.controls())
        self.mg_box = QWidget()
        mg = QVBoxLayout(self.mg_box)
        mg.addWidget(_section("Mute groups"))
        self.mute_groups = []
        for n in range(1, 5):
            b = ToggleControl(self, f"MGrp {n}", cq.mute_group_param(n))
            b.setMinimumHeight(48)
            mg.addWidget(b)
            self.mute_groups.append(b)
            self._register(b)
        note = QLabel("Which channels each DCA and mute group holds is set on the mixer "
                      "(CONFIG > CONTROL & NETWORK).")
        note.setWordWrap(True)
        note.setStyleSheet("color:#9aa0a6;")
        mg.addWidget(note)
        mg.addStretch(1)
        self.mg_box.setFixedWidth(200)
        sl.addWidget(self.mg_box)
        lay.addWidget(self.strip_area, 1)
        return w

    # ---- CHANNEL (the CQ app's PROCESSING page, limited to what the protocol reaches)
    def _build_channel(self):
        w = QWidget()
        lay = QVBoxLayout(w)
        top = QHBoxLayout()
        top.addWidget(QLabel("Channel"))
        self.ch_combo = QComboBox()
        for s in cq.SOURCES:
            self.ch_combo.addItem(s.label, s.key)
        self.ch_combo.currentIndexChanged.connect(
            lambda i: self.select_channel(SOURCE_BY_KEY[self.ch_combo.itemData(i)]))
        top.addWidget(self.ch_combo)
        self.ch_title = QLabel("")
        self.ch_title.setStyleSheet("font-size:18px; font-weight:bold; padding-left:12px;")
        top.addWidget(self.ch_title)
        top.addStretch(1)
        lay.addLayout(top)

        cols = QHBoxLayout()
        # left: main mix
        left = QVBoxLayout()
        left.addWidget(_section("Main LR"))
        self.ch_level = LevelControl(self, label="")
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

    def _show_bank(self, i):
        self.bank = i
        self.bank_group.button(i).setChecked(True)
        name, keys = BANKS[i]
        for k, st in self.strips.items():
            st.setVisible(k in keys)
        for st in self.master_strips.values():
            st.setVisible(name == "Outputs")
        for st in self.dca_strips:
            st.setVisible(name == "DCAs")
        self.mg_box.setVisible(name == "DCAs")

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
        i = self.ch_combo.findData(src.key)
        if i != self.ch_combo.currentIndex():
            self.ch_combo.blockSignals(True)
            self.ch_combo.setCurrentIndex(i)
            self.ch_combo.blockSignals(False)
        self.ch_title.setText(self.strips[src.key].name.text().replace("\n", "  "))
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
        names = self.track_names() or {}
        for i in range(16):
            st = self.strips[f"ip{i + 1}"]
            n = names.get(i)
            st.name.setText(f"Ip {i + 1}\n{n}" if n and not n.startswith("Input ") else f"Ip {i + 1}")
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
