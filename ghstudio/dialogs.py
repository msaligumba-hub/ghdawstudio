"""Settings and Export dialogs."""
from __future__ import annotations

import os
import threading

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (QDialog, QFormLayout, QComboBox, QSpinBox, QCheckBox, QDialogButtonBox,
                               QLabel, QLineEdit, QPushButton, QHBoxLayout, QVBoxLayout, QFileDialog,
                               QGroupBox, QRadioButton, QProgressDialog, QMessageBox, QWidget, QGridLayout)

from . import audio_backend as ab
from . import export
from .session import Session

CQ_HELP = (
    "<b>Using the Allen &amp; Heath CQ-18T</b><br>"
    "1. Install the <i>CQ USB Audio Driver</i> (ASIO) from Allen &amp; Heath's CQ-18T page, then restart.<br>"
    "2. Connect the CQ's <b>USB-B</b> port to this computer.<br>"
    "3. On the CQ: <b>CONFIG &gt; USB / SD</b> tab: Stream Mode <b>Multitrack</b>, "
    "and the same sample rate as here.<br>"
    "4. Here, choose <b>ASIO</b> and the Allen &amp; Heath device. The CQ-18T sends 24 channels to the computer "
    "(inputs 1-16, then the stereo pairs; the last pair is Main L/R) and takes 22 back."
)


class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Audio settings")
        self.setMinimumWidth(620)
        self.devices = ab.list_devices()
        self.result_settings = dict(settings)

        lay = QVBoxLayout(self)
        help_lbl = QLabel(CQ_HELP)
        help_lbl.setWordWrap(True)
        help_lbl.setStyleSheet("background:#151a21; border:1px solid #262c36; padding:8px; border-radius:6px;")
        lay.addWidget(help_lbl)
        if ab.backend_error():
            warn = QLabel(f"Sound system not available: {ab.backend_error()}. Only Demo mode works.")
            warn.setWordWrap(True)
            warn.setStyleSheet("color:#e0b03f;")
            lay.addWidget(warn)

        form = QFormLayout()
        self.hostapi = QComboBox()
        apis = []
        for d in self.devices:
            if d.hostapi not in apis:
                apis.append(d.hostapi)
        # ASIO first, it's what the CQ wants on Windows
        apis.sort(key=lambda a: (a != "ASIO", a == ab.DEMO_HOSTAPI, a))
        self.hostapi.addItems(apis)
        form.addRow("Driver type", self.hostapi)
        self.in_dev = QComboBox()
        form.addRow("Record from", self.in_dev)
        self.out_dev = QComboBox()
        form.addRow("Play to", self.out_dev)
        self.rate = QComboBox()
        for r in (48000, 96000, 44100):
            self.rate.addItem(f"{r} Hz", r)
        form.addRow("Sample rate", self.rate)
        self.depth = QComboBox()
        self.depth.addItem("24-bit WAV (recommended)", "PCM_24")
        self.depth.addItem("32-bit float WAV (larger files)", "FLOAT")
        form.addRow("Recording format", self.depth)

        mix_row = QHBoxLayout()
        self.mix_l = QSpinBox()
        self.mix_r = QSpinBox()
        for sp in (self.mix_l, self.mix_r):
            sp.setRange(1, 32)
        mix_row.addWidget(QLabel("Left"))
        mix_row.addWidget(self.mix_l)
        mix_row.addWidget(QLabel("Right"))
        mix_row.addWidget(self.mix_r)
        mix_row.addStretch(1)
        mix_w = QWidget()
        mix_w.setLayout(mix_row)
        form.addRow("Stereo mix plays on outputs", mix_w)
        self.soundcheck = QCheckBox("Virtual soundcheck: send each track back to the mixer on its own USB channel")
        self.soundcheck.setToolTip("Track 1 plays on USB return 1, track 2 on return 2, and so on. On the CQ, set those "
                                   "channels' input source to USB to mix the recording like a live band.")
        form.addRow("", self.soundcheck)

        folder_row = QHBoxLayout()
        self.folder = QLineEdit()
        browse = QPushButton("Browse…")
        browse.clicked.connect(self._browse)
        folder_row.addWidget(self.folder, 1)
        folder_row.addWidget(browse)
        fw = QWidget()
        fw.setLayout(folder_row)
        form.addRow("Recordings folder", fw)
        lay.addLayout(form)

        self.info = QLabel()
        self.info.setStyleSheet("color:#9aa0a6;")
        lay.addWidget(self.info)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

        self.hostapi.currentTextChanged.connect(self._fill_devices)
        self.in_dev.currentIndexChanged.connect(self._update_info)
        self.out_dev.currentIndexChanged.connect(self._update_info)

        # load current values
        cur_api = settings.get("hostapi")
        if cur_api not in apis:
            cq = ab.find_cq_device(self.devices)
            cur_api = cq.hostapi if cq else apis[0]
        self.hostapi.setCurrentText(cur_api)
        self._fill_devices(cur_api)
        self._select(self.in_dev, settings.get("in_device"))
        self._select(self.out_dev, settings.get("out_device"))
        idx = self.rate.findData(int(settings.get("samplerate", 48000)))
        self.rate.setCurrentIndex(max(0, idx))
        self.depth.setCurrentIndex(max(0, self.depth.findData(settings.get("bit_depth", "PCM_24"))))
        self.mix_l.setValue(int(settings.get("mix_l", 1)))
        self.mix_r.setValue(int(settings.get("mix_r", 2)))
        self.soundcheck.setChecked(bool(settings.get("soundcheck", False)))
        self.folder.setText(settings.get("folder", ""))
        self._update_info()

    def _devs(self, api, need_in=False, need_out=False):
        return [d for d in self.devices if d.hostapi == api and (not need_in or d.max_inputs > 0)
                and (not need_out or d.max_outputs > 0)]

    def _fill_devices(self, api):
        self.in_dev.clear()
        self.out_dev.clear()
        ins = self._devs(api, need_in=True)
        ins.sort(key=lambda d: ("cq" not in d.name.lower() and "allen" not in d.name.lower(), d.name))
        for d in ins:
            self.in_dev.addItem(d.label, d.name)
        outs = self._devs(api, need_out=True)
        for d in outs:
            self.out_dev.addItem(d.label, d.name)
        # ASIO and Demo use one device for both directions
        single = api in ("ASIO", ab.DEMO_HOSTAPI)
        self.out_dev.setEnabled(not single)
        self._update_info()

    def _select(self, combo, name):
        if name:
            i = combo.findData(name)
            if i >= 0:
                combo.setCurrentIndex(i)

    def _device(self, name, api):
        for d in self.devices:
            if d.name == name and d.hostapi == api:
                return d
        return None

    def _update_info(self):
        api = self.hostapi.currentText()
        d = self._device(self.in_dev.currentData(), api)
        if d is None:
            self.info.setText("No device of this type found.")
            return
        msg = f"{d.max_inputs} tracks can be recorded from this device."
        if d.is_demo:
            msg = "Demo mode plays test tones on 24 inputs so you can try the app without the mixer."
        self.info.setText(msg)

    def _browse(self):
        f = QFileDialog.getExistingDirectory(self, "Recordings folder", self.folder.text())
        if f:
            self.folder.setText(f)

    def _accept(self):
        api = self.hostapi.currentText()
        in_name = self.in_dev.currentData()
        if not in_name:
            QMessageBox.warning(self, "Audio settings", "Choose a device to record from.")
            return
        single = api in ("ASIO", ab.DEMO_HOSTAPI)
        out_name = in_name if single else (self.out_dev.currentData() or in_name)
        rate = int(self.rate.currentData())
        d = self._device(in_name, api)
        err = ab.check_samplerate(d, rate, min(d.max_inputs, 32), 0) if d else None
        if err:
            QMessageBox.warning(self, "Audio settings",
                                f"{d.name} doesn't accept {rate} Hz right now.\n\n{err}\n\n"
                                "Check that the mixer's USB/SD sample rate matches.")
            return
        self.result_settings.update(hostapi=api, in_device=in_name, out_device=out_name, samplerate=rate,
                                    bit_depth=self.depth.currentData(), mix_l=self.mix_l.value(),
                                    mix_r=self.mix_r.value(), soundcheck=self.soundcheck.isChecked(),
                                    folder=self.folder.text().strip())
        self.accept()


class ExportDialog(QDialog):
    def __init__(self, session: Session, parent=None):
        super().__init__(parent)
        self.session = session
        self.setWindowTitle("Export")
        self.setMinimumWidth(520)
        lay = QVBoxLayout(self)

        rng = QGroupBox("What to export")
        rl = QVBoxLayout(rng)
        self.whole = QRadioButton("The whole recording")
        self.sel = QRadioButton("Only the selected part (drag on the timeline to select a song)")
        has_sel = session.sel_end > session.sel_start
        self.sel.setEnabled(has_sel)
        (self.sel if has_sel else self.whole).setChecked(True)
        rl.addWidget(self.whole)
        rl.addWidget(self.sel)
        lay.addWidget(rng)

        mix = QGroupBox("Stereo mix (uses each track's volume, pan, mute and solo)")
        ml = QFormLayout(mix)
        self.mix_wav = QCheckBox("WAV (full quality)")
        self.mix_wav.setChecked(True)
        ml.addRow(self.mix_wav)
        mp3_row = QHBoxLayout()
        self.mix_mp3 = QCheckBox("MP3")
        self.mix_mp3.setChecked(True)
        self.kbps = QComboBox()
        for k in (320, 192, 128):
            self.kbps.addItem(f"{k} kbps", k)
        mp3_row.addWidget(self.mix_mp3)
        mp3_row.addWidget(self.kbps)
        mp3_row.addStretch(1)
        mw = QWidget()
        mw.setLayout(mp3_row)
        ml.addRow(mw)
        self.normalize = QCheckBox("Make it loud enough (normalize the peak to -1 dB)")
        self.normalize.setChecked(True)
        ml.addRow(self.normalize)
        lay.addWidget(mix)

        st = QGroupBox("Stems (one file per track, all the same length)")
        sl = QVBoxLayout(st)
        self.stems = QCheckBox("Export stems")
        sl.addWidget(self.stems)
        self.stems_mix = QRadioButton("With each track's volume, pan and effects (stereo files)")
        self.stems_raw = QRadioButton("Exactly as recorded (mono files)")
        self.stems_raw.setChecked(True)
        sl.addWidget(self.stems_mix)
        sl.addWidget(self.stems_raw)
        lay.addWidget(st)

        form = QFormLayout()
        self.base = QLineEdit(session.name)
        form.addRow("File name", self.base)
        frow = QHBoxLayout()
        self.folder = QLineEdit(os.path.join(session.folder, "Exports"))
        b = QPushButton("Browse…")
        b.clicked.connect(self._browse)
        frow.addWidget(self.folder, 1)
        frow.addWidget(b)
        fw = QWidget()
        fw.setLayout(frow)
        form.addRow("Save to", fw)
        lay.addLayout(form)

        bb = QDialogButtonBox()
        go = bb.addButton("Export", QDialogButtonBox.AcceptRole)
        bb.addButton(QDialogButtonBox.Cancel)
        bb.accepted.connect(self._run)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.written: list[str] = []

    def _browse(self):
        f = QFileDialog.getExistingDirectory(self, "Save exports to", self.folder.text())
        if f:
            self.folder.setText(f)

    def _run(self):
        s = self.session
        start, end = (s.sel_start, s.sel_end) if self.sel.isChecked() else (None, None)
        folder = self.folder.text().strip()
        base = self.base.text().strip() or "Mix"
        base = "".join(c for c in base if c not in '\\/:*?"<>|')
        do_wav, do_mp3, do_stems = self.mix_wav.isChecked(), self.mix_mp3.isChecked(), self.stems.isChecked()
        if not (do_wav or do_mp3 or do_stems):
            QMessageBox.information(self, "Export", "Tick at least one thing to export.")
            return
        os.makedirs(folder, exist_ok=True)
        cancel = threading.Event()
        state = {"p": 0.0, "done": False, "error": None, "files": []}

        def work():
            try:
                parts = int(do_wav or do_mp3) + int(do_stems)
                k = 0
                if do_wav or do_mp3:
                    state["files"] += export.export_mix(
                        s, os.path.join(folder, base + ".wav") if do_wav else None,
                        os.path.join(folder, base + ".mp3") if do_mp3 else None,
                        start=start, end=end, normalize=self.normalize.isChecked(),
                        mp3_kbps=self.kbps.currentData(), cancel=cancel,
                        progress=lambda p: state.__setitem__("p", (k + p) / parts))
                    k += 1
                if do_stems:
                    kk = k
                    state["files"] += export.export_stems(
                        s, os.path.join(folder, base + " stems"), start=start, end=end,
                        with_mix_settings=self.stems_mix.isChecked(), cancel=cancel,
                        progress=lambda p: state.__setitem__("p", (kk + p) / parts))
            except export.Cancelled:
                state["error"] = "cancelled"
            except Exception as exc:
                state["error"] = str(exc)
            state["done"] = True

        dlg = QProgressDialog("Exporting…", "Cancel", 0, 1000, self)
        dlg.setWindowModality(Qt.WindowModal)
        dlg.setMinimumDuration(0)
        dlg.canceled.connect(cancel.set)
        threading.Thread(target=work, daemon=True).start()
        timer = QTimer(dlg)

        def tick():
            dlg.setValue(int(state["p"] * 1000))
            if state["done"]:
                timer.stop()
                dlg.reset()
                if state["error"] and state["error"] != "cancelled":
                    QMessageBox.warning(self, "Export", f"Export failed: {state['error']}")
                elif not state["error"]:
                    self.written = state["files"]
                    self.accept()

        timer.timeout.connect(tick)
        timer.start(100)


class InputsDialog(QDialog):
    """Tick the inputs that get a recording track."""

    def __init__(self, n_inputs: int, used: set, names: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Choose inputs to record")
        lay = QVBoxLayout(self)
        info = QLabel("Each ticked input gets its own track. On the CQ-18T, inputs 1-16 are the 16 channels, "
                      "then come the stereo pairs (17-24).")
        info.setWordWrap(True)
        lay.addWidget(info)
        grid = QGridLayout()
        grid.setHorizontalSpacing(18)
        self.boxes = []
        rows = 8
        for ch in range(n_inputs):
            label = f"Input {ch + 1}" + (f" · {names[ch]}" if names.get(ch) else "")
            cb = QCheckBox(label)
            cb.setChecked(ch in used)
            grid.addWidget(cb, ch % rows, ch // rows)
            self.boxes.append(cb)
        lay.addLayout(grid)
        quick = QHBoxLayout()
        for text, fn in (("All", lambda ch: True), ("None", lambda ch: False),
                         ("Inputs 1-16", lambda ch: ch < 16)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, fn=fn: [cb.setChecked(fn(i)) for i, cb in enumerate(self.boxes)])
            quick.addWidget(b)
        quick.addStretch(1)
        lay.addLayout(quick)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)

    def selected(self) -> set:
        return {i for i, cb in enumerate(self.boxes) if cb.isChecked()}
