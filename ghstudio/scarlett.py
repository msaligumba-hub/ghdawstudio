"""The 2i2 page: a Focusrite Scarlett 2i2 (4th Gen) next to the CQ.

Recording from the 2i2 works like any audio interface (pick it in the gear's audio
settings). The controls here reach the 2i2 through Focusrite Control 2's MIDI control,
so Focusrite Control 2 has to be open, with its MIDI Control set to the virtual MIDI
cable chosen here. It doesn't report the 2i2's settings back, so each control shows
what GH Studio last sent.
"""
from __future__ import annotations

from PySide6.QtCore import Qt, QTimer, QSettings, Signal
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QGridLayout, QLabel, QPushButton, QComboBox,
                               QFrame, QSizePolicy, QSlider, QScrollArea)

from . import theme
from . import focusrite as fr
from .fxdialog import Knob
from .widgets import Meter

APP_NAME = "GH Studio"
RED = "#e5534b"


def _card(title=None):
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(14, 10, 14, 12)
    v.setSpacing(8)
    if title:
        l = QLabel(title.upper())
        l.setObjectName("section")
        v.addWidget(l)
    return f, v


def _hint(text):
    l = QLabel(text)
    l.setObjectName("hint")
    l.setWordWrap(True)
    return l


def _toggle(text, tip, on_color=theme.ACCENT):
    b = QPushButton(text)
    b.setCheckable(True)
    b.setToolTip(tip)
    b.setMinimumHeight(34)
    b.setStyleSheet(f"QPushButton {{ background:#212833; border:1px solid {theme.BORDER_2}; border-radius:7px;"
                    f" color:{theme.MUTED}; font-weight:800; font-size:12px; padding:4px 10px; }}"
                    "QPushButton:hover { color:white; }"
                    f"QPushButton:checked {{ background:{on_color}; border-color:{on_color}; color:white; }}")
    return b


def _press(text, tip):
    b = QPushButton(text)
    b.setToolTip(tip)
    b.setMinimumHeight(34)
    b.setStyleSheet(f"QPushButton {{ background:#212833; border:1px solid {theme.BORDER_2}; border-radius:7px;"
                    f" color:{theme.TEXT_2}; font-weight:700; font-size:12px; padding:4px 10px; }}"
                    "QPushButton:hover { color:white; border-color:#4a5462; }"
                    f"QPushButton:pressed {{ background:{theme.ACCENT}; color:white; }}")
    return b


class Dot(QWidget):
    """A small light that blinks when GH Studio sends something."""

    def __init__(self):
        super().__init__()
        self.setFixedSize(10, 10)
        self.color = QColor("#3d444d")

    def set_color(self, c):
        self.color = QColor(c)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(self.color)
        p.drawEllipse(1, 1, 8, 8)
        p.end()


class InputCard(QFrame):
    """One of the 2i2's two inputs: gain, Auto Gain, 48V, Air, Inst and Clip Safe."""

    def __init__(self, page, n):
        super().__init__()
        self.page, self.n = page, n
        self.setObjectName("card")
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 10, 14, 12)
        v.setSpacing(10)
        head = QHBoxLayout()
        badge = QLabel(str(n + 1))
        badge.setStyleSheet(f"QLabel {{ background:{RED}; color:white; border-radius:5px; font-size:12px;"
                            " font-weight:800; padding:2px 8px; }")
        head.addWidget(badge)
        t = QLabel(f"Input {n + 1}")
        t.setStyleSheet(f"font-size:15px; font-weight:700; color:{theme.TEXT};")
        head.addWidget(t)
        head.addStretch(1)
        v.addLayout(head)

        mid = QHBoxLayout()
        mid.setSpacing(14)
        self.meter = Meter(width=10)
        self.meter.setFixedHeight(120)
        self.meter.setToolTip("Input level, when the 2i2 is the audio device in the gear's settings")
        mid.addWidget(self.meter)
        kc = QVBoxLayout()
        self.gain = Knob("Gain", 0, 127, 64, page.load(f"in{n}/gain", 64), fmt=lambda x: f"{x / 127 * 100:.0f}%",
                         color=RED)
        self.gain.setFixedSize(92, 100)
        self.gain.setToolTip("Preamp gain, from minimum to maximum. Focusrite Control 2 shows it in dB.\n"
                             "Drag up or down, or use the mouse wheel. Double-click for the middle.")
        self.gain.valueChanged.connect(self._gain)
        kc.addWidget(self.gain, 0, Qt.AlignHCenter)
        self.auto = _press("Auto Gain", "Play or sing into this input for about 10 seconds while the 2i2 "
                                        "sets the gain. Press again to cancel.")
        self.auto.pressed.connect(lambda: page.send_cc(fr.AUTO_GAIN[n], 127))
        self.auto.released.connect(lambda: page.send_cc(fr.AUTO_GAIN[n], 0))
        kc.addWidget(self.auto)
        mid.addLayout(kc)
        mid.addStretch(1)
        v.addLayout(mid)

        grid = QGridLayout()
        grid.setSpacing(6)
        self.phantom = _toggle("48V", "Phantom power for condenser mics. Leave it off for dynamic mics "
                                      "and instruments.", on_color=RED)
        self.air = _toggle("AIR", "Air: the brighter sound of Focusrite's ISA preamp")
        self.safe = _toggle("SAFE", "Clip Safe: the 2i2 turns the gain down before the signal clips")
        for b, key in ((self.phantom, "phantom"), (self.air, "air"), (self.safe, "safe")):
            b.setChecked(page.load(f"in{n}/{key}", False))
        self.phantom.toggled.connect(lambda on: page.toggle_cc(f"in{n}/phantom", fr.PHANTOM[n], on))
        self.air.toggled.connect(lambda on: page.toggle_cc(f"in{n}/air", fr.AIR[n], on))
        self.safe.toggled.connect(lambda on: page.toggle_nrpn(f"in{n}/safe", *fr.SAFE[n], on))
        self.inst = _press("INST ›", "Each press steps this input to the next type: mic, line, instrument. "
                                     "The 2i2's light and Focusrite Control 2 show which is on.")
        self.inst.clicked.connect(lambda: page.send_cc(fr.INST[n], 127))
        self.air_mode = _press("AIR MODE ›", "Each press switches Air between Presence and Presence & Drive")
        self.air_mode.clicked.connect(lambda: page.send_nrpn(*fr.AIR_MODE[n], 127))
        grid.addWidget(self.phantom, 0, 0)
        grid.addWidget(self.air, 0, 1)
        grid.addWidget(self.safe, 0, 2)
        grid.addWidget(self.inst, 1, 0)
        grid.addWidget(self.air_mode, 1, 1, 1, 2)
        v.addLayout(grid)

    def _gain(self, val):
        self.page.save(f"in{self.n}/gain", int(round(val)))
        self.page.send_cc(fr.GAIN[self.n], int(round(val)))

    def send_all(self):
        self.page.send_cc(fr.GAIN[self.n], int(round(self.gain.value())))
        self.page.send_cc(fr.PHANTOM[self.n], 127 if self.phantom.isChecked() else 0)
        self.page.send_cc(fr.AIR[self.n], 127 if self.air.isChecked() else 0)
        self.page.send_nrpn(*fr.SAFE[self.n], 127 if self.safe.isChecked() else 0)


class MixChannel(QFrame):
    """One channel of the Direct Monitor mix: level, pan, mute, solo."""

    def __init__(self, page, i):
        super().__init__()
        self.page, self.i = page, i
        self.setObjectName("card")
        self.setMinimumWidth(96)
        v = QVBoxLayout(self)
        v.setContentsMargins(8, 8, 8, 8)
        v.setSpacing(6)
        name = QLabel(fr.MIX_CHANNELS[i])
        name.setAlignment(Qt.AlignCenter)
        name.setStyleSheet(f"font-weight:700; color:{theme.TEXT}; font-size:12px;")
        v.addWidget(name)
        self.pan = Knob("Pan", 0, 127, 64, page.load(f"mix{i}/pan", 64),
                        fmt=lambda x: "C" if abs(x - 64) < 1 else (f"L{(64 - x) / 64 * 100:.0f}" if x < 64
                                                                   else f"R{(x - 64) / 63 * 100:.0f}"),
                        color=theme.ACCENT_HI)
        self.pan.valueChanged.connect(lambda x: self._send(f"mix{i}/pan", fr.MIX_PAN[i], x))
        v.addWidget(self.pan, 0, Qt.AlignHCenter)
        self.level = QSlider(Qt.Vertical)
        self.level.setRange(0, 127)
        self.level.setValue(page.load(f"mix{i}/level", 100))
        self.level.setFixedHeight(220)
        self.level.setStyleSheet(
            "QSlider::groove:vertical { background:#07090c; width:6px; border-radius:3px; }"
            "QSlider::sub-page:vertical { background:#07090c; border-radius:3px; }"
            f"QSlider::add-page:vertical {{ background:{theme.ACCENT}; border-radius:3px; }}"
            "QSlider::handle:vertical { background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #e8ecf1,"
            " stop:0.45 #b9c1cb, stop:0.5 #6e7681, stop:0.55 #b9c1cb, stop:1 #e8ecf1);"
            " border:1px solid #0b0e12; border-radius:3px; height:22px; width:38px; margin:0 -16px; }")
        self.level.setToolTip("Level in the Direct Monitor mix (double-click for the middle)")
        self.level.valueChanged.connect(lambda x: self._send(f"mix{i}/level", fr.MIX_LEVEL[i], x))
        self.level.mouseDoubleClickEvent = lambda e: self.level.setValue(100)
        v.addWidget(self.level, 1, Qt.AlignHCenter)
        self.readout = QLabel()
        self.readout.setAlignment(Qt.AlignCenter)
        self.readout.setStyleSheet(f"font-family:{theme.MONO}; color:{theme.TEXT_2}; font-size:11px;")
        v.addWidget(self.readout)
        row = QHBoxLayout()
        row.setSpacing(4)
        self.mute = _toggle("M", "Mute in the Direct Monitor mix", on_color=RED)
        self.solo = _toggle("S", "Solo in the Direct Monitor mix", on_color=theme.WARN)
        self.mute.setChecked(page.load(f"mix{i}/mute", False))
        self.solo.setChecked(page.load(f"mix{i}/solo", False))
        self.mute.toggled.connect(lambda on: page.toggle_cc(f"mix{i}/mute", fr.MIX_MUTE[i], on))
        self.solo.toggled.connect(lambda on: page.toggle_cc(f"mix{i}/solo", fr.MIX_SOLO[i], on))
        row.addWidget(self.mute)
        row.addWidget(self.solo)
        v.addLayout(row)
        self._readout()

    def _readout(self):
        self.readout.setText(f"{self.level.value() / 127 * 100:.0f}%")

    def _send(self, key, cc, val):
        val = int(round(val))
        self.page.save(key, val)
        self.page.send_cc(cc, val)
        self._readout()

    def send_all(self):
        self.page.send_cc(fr.MIX_LEVEL[self.i], self.level.value())
        self.page.send_cc(fr.MIX_PAN[self.i], int(round(self.pan.value())))
        self.page.send_cc(fr.MIX_MUTE[self.i], 127 if self.mute.isChecked() else 0)
        self.page.send_cc(fr.MIX_SOLO[self.i], 127 if self.solo.isChecked() else 0)


class ScarlettPage(QWidget):
    audio_settings_requested = Signal()
    connection_changed = Signal(bool)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.qs = QSettings("Greater Heights", APP_NAME)
        self.midi = fr.FocusriteMidi()
        self._blink = QTimer(self)
        self._blink.setSingleShot(True)
        self._blink.timeout.connect(lambda: self.dot.set_color(theme.GOOD if self.midi.connected else "#3d444d"))

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        lay = QHBoxLayout(body)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)

        # ---- left: connection and recording
        left = QVBoxLayout()
        left.setSpacing(12)
        cc, cl = _card("Focusrite Control 2")
        row = QHBoxLayout()
        self.dot = Dot()
        row.addWidget(self.dot)
        self.status = QLabel("Not connected")
        self.status.setStyleSheet(f"color:{theme.TEXT_2}; font-weight:700;")
        row.addWidget(self.status, 1)
        cl.addLayout(row)
        cl.addWidget(QLabel("MIDI port"))
        self.port = QComboBox()
        self.port.setMinimumWidth(220)
        cl.addWidget(self.port)
        prow = QHBoxLayout()
        self.refresh_btn = QPushButton("Refresh")
        self.refresh_btn.clicked.connect(self.refresh_ports)
        prow.addWidget(self.refresh_btn)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.clicked.connect(self.toggle_connect)
        prow.addWidget(self.connect_btn)
        cl.addLayout(prow)
        self.send_btn = QPushButton("Send all settings to the 2i2")
        self.send_btn.setToolTip("Sends every control on this page, so the 2i2 matches what you see here")
        self.send_btn.clicked.connect(self.send_all)
        cl.addWidget(self.send_btn)
        setup = _hint("One-time setup:\n"
                      "1. Install loopMIDI (free) and add a port.\n"
                      "2. Focusrite Control 2 > Preferences > Application > MIDI Control: that port, "
                      "All channels.\n"
                      "3. Pick the same port here and press Connect.")
        cl.addWidget(setup)
        cl.addWidget(_hint("Keep Focusrite Control 2 open. It doesn't report the 2i2's settings back, so "
                           "this page shows what GH Studio last sent."))
        left.addWidget(cc)

        rc, rl = _card("Record from the 2i2")
        rl.addWidget(_hint("Choose Focusrite USB ASIO in the audio settings, then start a new session. "
                           "GH Studio records from one interface at a time."))
        ab = QPushButton("Audio settings…")
        ab.clicked.connect(self.audio_settings_requested)
        rl.addWidget(ab)
        left.addWidget(rc)
        left.addStretch(1)
        lw = QWidget()
        lw.setLayout(left)
        lw.setFixedWidth(280)
        lay.addWidget(lw)

        # ---- middle: the two inputs
        self.inputs = [InputCard(self, 0), InputCard(self, 1)]
        ins = QVBoxLayout()
        ins.setSpacing(12)
        for c in self.inputs:
            ins.addWidget(c)
        ins.addStretch(1)
        iw = QWidget()
        iw.setLayout(ins)
        iw.setMinimumWidth(300)
        lay.addWidget(iw, 1)

        # ---- right: the Direct Monitor mix
        mc, ml = _card("Direct Monitor mix")
        ml.addWidget(_hint("What you hear in the 2i2's headphones and speakers while Direct Monitor is on: "
                           "the two inputs with no delay, plus playback from the computer."))
        strips = QHBoxLayout()
        strips.setSpacing(8)
        self.mix = [MixChannel(self, i) for i in range(4)]
        for m in self.mix:
            strips.addWidget(m)
        ml.addLayout(strips)
        ml.addSpacing(6)
        only = QLabel("ON THE 2I2 ITSELF")
        only.setObjectName("section")
        ml.addWidget(only)
        ml.addWidget(_hint("Direct Monitor on or off, and the headphone and speaker volume. Focusrite's MIDI "
                           "control doesn't include them."))
        ml.addStretch(1)
        mw = mc
        mw.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        lay.addWidget(mw, 2)

        self.refresh_ports()
        self._update_status()

    # ---- settings
    def load(self, key, default):
        v = self.qs.value(f"scarlett/{key}", default)
        if isinstance(default, bool):
            return v in (True, "true", "1", 1)
        try:
            return type(default)(v)
        except (TypeError, ValueError):
            return default

    def save(self, key, value):
        self.qs.setValue(f"scarlett/{key}", value)

    # ---- MIDI
    def refresh_ports(self):
        ports = fr.list_outputs()
        cur = self.midi.port or self.port.currentText() or self.qs.value("scarlett/port", "") or ""
        self.port.blockSignals(True)
        self.port.clear()
        if ports:
            self.port.addItems(ports)
            self.port.setCurrentText(fr.guess_port(ports, cur))
        else:
            self.port.addItem("No MIDI ports found: install loopMIDI")
        self.port.blockSignals(False)
        self.port.setEnabled(bool(ports))
        self.connect_btn.setEnabled(bool(ports) or self.midi.connected)

    def toggle_connect(self):
        if self.midi.connected:
            self.midi.close()
        else:
            try:
                self.midi.open(self.port.currentText())
                self.qs.setValue("scarlett/port", self.midi.port)
            except Exception as exc:
                self.status.setText(f"Couldn't open the port: {exc}")
                self.status.setToolTip(str(exc))
                return
        self._update_status()

    def auto_connect(self):
        """Connect to the port used last time, if it's there."""
        saved = self.qs.value("scarlett/port", "") or ""
        if saved and not self.midi.connected and saved in fr.list_outputs():
            try:
                self.midi.open(saved)
            except Exception:
                pass
        self._update_status()

    def _update_status(self):
        on = self.midi.connected
        self.status.setText(f"Sending to {self.midi.port}" if on else "Not connected")
        self.status.setToolTip("")
        self.connect_btn.setText("Disconnect" if on else "Connect")
        self.send_btn.setEnabled(on)
        self.dot.set_color(theme.GOOD if on else "#3d444d")
        self.connection_changed.emit(on)

    def _activity(self, ok):
        if self.midi.connected:
            self.dot.set_color(theme.ACCENT_HI if ok else theme.BAD)
            self._blink.start(120)

    def send_cc(self, cc, value):
        self._activity(self.midi.cc(cc, value))

    def send_nrpn(self, msb, lsb, value):
        self._activity(self.midi.nrpn(msb, lsb, value))

    def toggle_cc(self, key, cc, on):
        self.save(key, bool(on))
        self.send_cc(cc, 127 if on else 0)

    def toggle_nrpn(self, key, msb, lsb, on):
        self.save(key, bool(on))
        self.send_nrpn(msb, lsb, 127 if on else 0)

    def send_all(self):
        for c in self.inputs:
            c.send_all()
        for m in self.mix:
            m.send_all()

    def set_input_levels(self, peaks):
        for i, c in enumerate(self.inputs):
            c.meter.set_level(0.0 if peaks is None or i >= len(peaks) else float(peaks[i]))

    def shutdown(self):
        self.midi.close()
