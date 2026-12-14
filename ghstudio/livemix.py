"""Live Mix page: control the CQ mixer's faders, mutes and pans from the laptop."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal, QObject, QSettings
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton,
                               QComboBox, QSlider, QToolButton, QScrollArea, QFrame, QSpinBox,
                               QMessageBox, QSizePolicy)

from . import cqcontrol as cq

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
    return "-inf" if db is None else f"{db:+.1f}"


class _Bridge(QObject):
    update = Signal(int, int)
    status = Signal(bool, str)


BTN_STYLE = ("QToolButton {{ background:#3a3e45; color:#d0d4d8; border-radius:3px; font-weight:bold; }}"
             "QToolButton:checked {{ background:{c}; color:white; }}")


class Strip(QFrame):
    """One channel: pan (Main LR only), mute, fader."""

    def __init__(self, title: str, page: "LiveMixPage", with_pan=True, width=74, mute_label="MUTE"):
        super().__init__()
        self.page = page
        self.level_param = None
        self.mute_param = None
        self.pan_param = None
        self.setFixedWidth(width)
        self.setObjectName("strip")
        self.setStyleSheet("#strip { background:#26292e; border-right:1px solid #16181b; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(4, 6, 4, 6)
        lay.setSpacing(4)
        self.name = QLabel(title)
        self.name.setAlignment(Qt.AlignCenter)
        self.name.setWordWrap(True)
        self.name.setFixedHeight(30)
        self.name.setStyleSheet("color:#e8eaed; font-weight:bold;")
        lay.addWidget(self.name)
        self.pan = QSlider(Qt.Horizontal)
        self.pan.setRange(-100, 100)
        self.pan.setToolTip("Pan in Main LR (double-click to centre)")
        self.pan.valueChanged.connect(self._pan_moved)
        self.pan.mouseDoubleClickEvent = lambda e: self.pan.setValue(0)
        self.pan.setVisible(with_pan)
        lay.addWidget(self.pan)
        self.mute = QToolButton()
        self.mute.setText(mute_label)
        self.mute.setCheckable(True)
        self.mute.setFixedHeight(26)
        self.mute.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.mute.setStyleSheet(BTN_STYLE.format(c="#d83a3a"))
        self.mute.toggled.connect(self._mute_toggled)
        lay.addWidget(self.mute)
        self.fader = QSlider(Qt.Vertical)
        self.fader.setRange(0, 1000)
        self.fader.setValue(0)
        self.fader.setMinimumHeight(220)
        self.fader.setToolTip("Level (double-click for 0 dB)")
        self.fader.valueChanged.connect(self._fader_moved)
        self.fader.mouseDoubleClickEvent = lambda e: self.fader.setValue(750)
        fl = QHBoxLayout()
        fl.addStretch(1)
        fl.addWidget(self.fader)
        fl.addStretch(1)
        lay.addLayout(fl, 1)
        self.db = QLabel("?")
        self.db.setAlignment(Qt.AlignCenter)
        self.db.setStyleSheet("color:#c8ccd0; font-family:Consolas, monospace;")
        lay.addWidget(self.db)

    # ---- user actions -> mixer
    def _fader_moved(self, pos):
        db = pos_to_db(pos)
        self.db.setText(fmt_db(db))
        if self.level_param is not None:
            self.page.send(self.level_param, cq.db_to_value(db))

    def _mute_toggled(self, on):
        if self.mute_param is not None:
            self.page.send(self.mute_param, cq.mute_value(on))

    def _pan_moved(self, v):
        self.pan.setToolTip(f"Pan {'C' if v == 0 else (f'L{-v}' if v < 0 else f'R{v}')}")
        if self.pan_param is not None:
            self.page.send(self.pan_param, cq.pan_to_value(v / 100))

    # ---- mixer -> display (no echo back)
    def show_level(self, value):
        self.fader.blockSignals(True)
        if value is None:
            self.fader.setValue(0)
            self.db.setText("?")
        else:
            db = cq.value_to_db(value)
            self.fader.setValue(db_to_pos(db))
            self.db.setText(fmt_db(db))
        self.fader.blockSignals(False)

    def show_mute(self, value):
        self.mute.blockSignals(True)
        self.mute.setChecked(bool(value and value & 1))
        self.mute.blockSignals(False)

    def show_pan(self, value):
        self.pan.blockSignals(True)
        self.pan.setValue(0 if value is None else int(round(cq.value_to_pan(value) * 100)))
        self.pan.blockSignals(False)


class LiveMixPage(QWidget):
    def __init__(self, track_names=None, parent=None):
        super().__init__(parent)
        self.qs = QSettings("Greater Heights", "GH Studio")
        self.conn = cq.CQConnection()
        self.bridge = _Bridge()
        self.bridge.update.connect(self._on_update)
        self.bridge.status.connect(self._on_status)
        self.conn.on_update = lambda p, v: self.bridge.update.emit(p, v)
        self.conn.on_status = lambda ok, m: self.bridge.status.emit(ok, m)
        self.mix = "Main LR"
        self.track_names = track_names or (lambda: {})

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        # ---- connection bar
        bar = QHBoxLayout()
        bar.addWidget(QLabel("Connect by"))
        self.how = QComboBox()
        self.how.addItems(["Network (Wi-Fi / Ethernet)", "USB MIDI"])
        self.how.currentIndexChanged.connect(self._how_changed)
        bar.addWidget(self.how)
        self.ip = QLineEdit(self.qs.value("cq_ip", ""))
        self.ip.setPlaceholderText("Mixer IP address, e.g. 192.168.1.70")
        self.ip.setFixedWidth(220)
        bar.addWidget(self.ip)
        self.midi_port = QComboBox()
        self.midi_port.setMinimumWidth(220)
        bar.addWidget(self.midi_port)
        self.connect_btn = QPushButton("Connect")
        self.connect_btn.clicked.connect(self._toggle_connect)
        bar.addWidget(self.connect_btn)
        self.status = QLabel("Not connected")
        self.status.setStyleSheet("color:#9aa0a6; padding-left:8px;")
        bar.addWidget(self.status, 1)
        outer.addLayout(bar)

        bar2 = QHBoxLayout()
        bar2.addWidget(QLabel("Faders control"))
        self.mix_combo = QComboBox()
        self.mix_combo.addItems(cq.MIXES)
        self.mix_combo.setToolTip("Main LR is the front-of-house mix. Out 1-6 are the monitor / aux mixes. "
                                  "FX 1-4 are the effect sends.")
        self.mix_combo.currentTextChanged.connect(self._mix_changed)
        bar2.addWidget(self.mix_combo)
        self.refresh_btn = QPushButton("Read from mixer")
        self.refresh_btn.setToolTip("Ask the mixer for its current fader, mute and pan positions")
        self.refresh_btn.clicked.connect(self.request_all)
        bar2.addWidget(self.refresh_btn)
        bar2.addStretch(1)
        bar2.addWidget(QLabel("Scene"))
        self.scene = QSpinBox()
        self.scene.setRange(1, 100)
        bar2.addWidget(self.scene)
        self.scene_btn = QPushButton("Recall")
        self.scene_btn.clicked.connect(self._recall_scene)
        bar2.addWidget(self.scene_btn)
        outer.addLayout(bar2)

        # ---- strips
        strips_w = QWidget()
        sl = QHBoxLayout(strips_w)
        sl.setContentsMargins(0, 0, 0, 0)
        sl.setSpacing(0)
        self.strips: dict[str, Strip] = {}
        for s in cq.SOURCES:
            st = Strip(s.label, self)
            st.source = s
            sl.addWidget(st)
            self.strips[s.key] = st
        sep = QFrame()
        sep.setFixedWidth(8)
        sl.addWidget(sep)
        self.dcas = []
        for n in range(1, 5):
            st = Strip(f"DCA {n}", self, with_pan=False)
            st.level_param = cq.dca_level_param(n)
            st.mute_param = cq.dca_mute_param(n)
            st.setStyleSheet("#strip { background:#2d2a35; border-right:1px solid #16181b; }")
            sl.addWidget(st)
            self.dcas.append(st)
        self.master = Strip("Main LR", self, with_pan=False, width=90)
        self.master.setStyleSheet("#strip { background:#35302a; }")
        sl.addWidget(self.master)
        self.scroll = QScrollArea()
        self.scroll.setWidget(strips_w)
        self.scroll.setWidgetResizable(True)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll, 1)

        mg = QHBoxLayout()
        mg.addWidget(QLabel("Mute groups"))
        self.mute_groups = []
        for n in range(1, 5):
            b = QToolButton()
            b.setText(f"MG {n}")
            b.setCheckable(True)
            b.setFixedSize(60, 28)
            b.setStyleSheet(BTN_STYLE.format(c="#d83a3a"))
            b.toggled.connect(lambda on, n=n: self.send(cq.mute_group_param(n), cq.mute_value(on)))
            mg.addWidget(b)
            self.mute_groups.append(b)
        mg.addStretch(1)
        note = QLabel("Changes here change the live sound straight away. Moving a fader on the CQ updates this page.")
        note.setStyleSheet("color:#9aa0a6;")
        mg.addWidget(note)
        outer.addLayout(mg)

        self._how_changed(0)
        self._mix_changed("Main LR")
        self._set_enabled(False)

    # ---------------------------------------------------------------- params
    def _all_params(self):
        params = []
        for st in list(self.strips.values()) + self.dcas + [self.master]:
            for p in (st.level_param, st.mute_param, st.pan_param):
                if p is not None:
                    params.append(p)
        params += [cq.mute_group_param(n) for n in range(1, 5)]
        return params

    def _mix_changed(self, mix):
        self.mix = mix
        for st in self.strips.values():
            src = st.source
            st.level_param = cq.level_param(src, mix)
            st.mute_param = cq.mute_param(src)
            st.pan_param = cq.pan_param(src) if mix == "Main LR" else None
            st.pan.setVisible(mix == "Main LR")
            st.setEnabled(st.level_param is not None and self.conn.connected)
            st.show_level(self.conn.values.get(st.level_param))
            st.show_pan(self.conn.values.get(st.pan_param))
            st.show_mute(self.conn.values.get(st.mute_param))
        self.master.name.setText(mix)
        self.master.level_param = cq.master_level_param(mix)
        self.master.mute_param = cq.master_mute_param(mix)
        self.master.mute.setVisible(self.master.mute_param is not None)
        self.master.show_level(self.conn.values.get(self.master.level_param))
        self.master.show_mute(self.conn.values.get(self.master.mute_param))
        if self.conn.connected:
            self.request_all()
        self.update_names()

    def update_names(self):
        names = self.track_names() or {}
        for i in range(16):
            st = self.strips[f"ip{i + 1}"]
            n = names.get(i)
            st.name.setText(f"{i + 1}\n{n}" if n and not n.startswith("Input ") else f"Ip {i + 1}")

    def request_all(self):
        if self.conn.connected:
            self.conn.request(self._all_params())

    # ---------------------------------------------------------------- connection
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
                QMessageBox.information(self, "Live mix", "Type the mixer's IP address. On the CQ it's under "
                                        "CONFIG > NETWORK, or in the CQ MixPad app's connection screen.")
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
        for st in list(self.strips.values()) + self.dcas + [self.master]:
            st.setEnabled(on and st.level_param is not None)
        for b in self.mute_groups + [self.refresh_btn, self.scene_btn]:
            b.setEnabled(on)

    def _on_update(self, param, value):
        for st in list(self.strips.values()) + self.dcas + [self.master]:
            if param == st.level_param:
                st.show_level(value)
            if param == st.mute_param:
                st.show_mute(value)
            if param == st.pan_param:
                st.show_pan(value)
        for n, b in enumerate(self.mute_groups, start=1):
            if param == cq.mute_group_param(n):
                b.blockSignals(True)
                b.setChecked(bool(value & 1))
                b.blockSignals(False)

    def send(self, param, value):
        if self.conn.connected:
            self.conn.set(param, value)

    def _recall_scene(self):
        n = self.scene.value()
        r = QMessageBox.question(self, "Recall scene",
                                 f"Recall scene {n} on the mixer? This changes the live sound straight away.")
        if r == QMessageBox.Yes:
            self.conn.recall_scene(n)
            self.status.setText(f"Recalled scene {n}")
            # the desk changes many settings: read them back
            from PySide6.QtCore import QTimer
            QTimer.singleShot(500, self.request_all)

    def shutdown(self):
        self.conn.disconnect()
