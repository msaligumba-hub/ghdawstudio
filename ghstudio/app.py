"""GH Studio main window."""
from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys

from PySide6.QtCore import Qt, QTimer, QSettings, QUrl, QObject, Signal
from PySide6.QtGui import QAction, QKeySequence, QPalette, QColor, QDesktopServices, QShortcut, QIcon
from PySide6.QtWidgets import (QApplication, QMainWindow, QToolBar, QLabel, QFileDialog, QInputDialog,
                               QMessageBox, QWidget, QSizePolicy, QToolButton, QSlider, QHBoxLayout,
                               QTabWidget)

from . import __version__
from . import audio_backend as ab
from .dialogs import SettingsDialog, ExportDialog
from .engine import AudioEngine, STOPPED, PLAYING, RECORDING
from .session import Session, SESSION_FILE
from .timeline import Timeline
from .mixer import MixerPage
from . import updater
from . import shortcuts
from .widgets import fmt_time, Meter

APP_NAME = "GH Studio"


def default_folder() -> str:
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "GH Studio")


class _UpdateBridge(QObject):
    done = Signal(object, object, bool)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1400, 860)
        self.qs = QSettings("Greater Heights", APP_NAME)
        self.settings = json.loads(self.qs.value("audio", "{}") or "{}")
        self.settings.setdefault("folder", default_folder())
        self.engine = AudioEngine()
        self.engine.on_recording_saved = lambda s: None
        self.session: Session | None = None
        self._last_state = STOPPED
        self._dirty = False

        self.timeline = Timeline(self.engine)
        self.timeline.session_changed.connect(self._mark_dirty)
        self.live = MixerPage(track_names=self._track_names)
        self.timeline.session_changed.connect(self.live.update_names)
        self.tabs = QTabWidget()
        self.tabs.addTab(self.timeline, "Record && Play")
        self.tabs.addTab(self.live, "Mixer (control the CQ)")
        self.setCentralWidget(self.tabs)
        self._build_toolbar()
        self._build_status()

        self.timer = QTimer(self)
        self.timer.timeout.connect(self._tick)
        self.timer.start(33)
        self.save_timer = QTimer(self)
        self.save_timer.timeout.connect(self._autosave)
        self.save_timer.start(3000)

        self._upd = _UpdateBridge()
        self._upd.done.connect(self._update_checked)
        QTimer.singleShot(0, self._startup)
        QTimer.singleShot(4000, lambda: self.check_updates(manual=False))
        QTimer.singleShot(1500, self._first_run_shortcuts)

    # ------------------------------------------------------------ UI
    def _build_toolbar(self):
        tb = QToolBar("Main")
        tb.setMovable(False)
        tb.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.addToolBar(tb)

        def act(text, tip, slot, shortcut=None, checkable=False):
            a = QAction(text, self)
            a.setToolTip(tip + (f"  ({shortcut})" if shortcut else ""))
            a.triggered.connect(slot)
            a.setCheckable(checkable)
            if shortcut:
                a.setShortcut(QKeySequence(shortcut))
            tb.addAction(a)
            return a

        act("New", "Start a new recording session", self.new_session, "Ctrl+N")
        act("Open", "Open a saved session", self.open_session, "Ctrl+O")
        tb.addSeparator()
        self.a_home = act("⏮", "Go to start", self.go_start, "Home")
        self.a_play = act("▶ Play", "Play / pause (Space)", self.toggle_play)
        self.a_stop = act("■ Stop", "Stop and go back to where playback started", self.stop)
        self.a_rec = act("● Record", "Record the armed tracks", self.toggle_record, "Ctrl+R")
        self.a_loop = act("⟲ Loop", "Loop the selected part", self.toggle_loop, "L", checkable=True)
        QShortcut(QKeySequence("Space"), self, activated=self.toggle_play)
        tb.addSeparator()

        self.time_label = QLabel("00:00.000")
        self.time_label.setStyleSheet("font: bold 20px 'Consolas', 'Courier New', monospace; color:#e8eaed;"
                                      " background:#15171a; padding:2px 10px; border-radius:4px;")
        self.time_label.setMinimumWidth(170)
        self.time_label.setAlignment(Qt.AlignCenter)
        tb.addWidget(self.time_label)
        self.rec_label = QLabel("")
        self.rec_label.setStyleSheet("color:#ff5050; font-weight:bold; padding-left:8px;")
        tb.addWidget(self.rec_label)

        tb.addSeparator()
        act("−", "Zoom out", lambda: self.timeline.zoom(1.5), "Ctrl+-")
        act("+", "Zoom in", lambda: self.timeline.zoom(1 / 1.5), "Ctrl+=")
        act("Fit", "Show the whole recording", self.timeline.zoom_to_fit, "Ctrl+0")

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        tb.addWidget(spacer)

        mw = QWidget()
        ml = QHBoxLayout(mw)
        ml.setContentsMargins(0, 0, 8, 0)
        ml.addWidget(QLabel("Master"))
        self.master = QSlider(Qt.Horizontal)
        self.master.setRange(-300, 60)
        self.master.setFixedWidth(120)
        self.master.setToolTip("Master volume for playback and export (double-click for 0 dB)")
        self.master.valueChanged.connect(self._master_changed)
        self.master.mouseDoubleClickEvent = lambda e: self.master.setValue(0)
        ml.addWidget(self.master)
        self.master_label = QLabel("0.0 dB")
        self.master_label.setFixedWidth(52)
        ml.addWidget(self.master_label)
        self.out_meter_l = Meter(width=8)
        self.out_meter_r = Meter(width=8)
        self.out_meter_l.setFixedHeight(28)
        self.out_meter_r.setFixedHeight(28)
        ml.addWidget(self.out_meter_l)
        ml.addWidget(self.out_meter_r)
        tb.addWidget(mw)

        act("Export…", "Export a stereo mix (WAV/MP3) or stems", self.export, "Ctrl+E")
        act("Settings…", "Choose the mixer, sample rate and outputs", self.open_settings)
        act("Folder", "Open this session's folder", self.open_folder)
        self.a_update = act("Updates", "Check for a newer GH Studio", lambda: self.check_updates(manual=True))
        if shortcuts.available():
            act("Shortcuts", "Put GH Studio on the Desktop and in the Start menu", self.make_shortcuts)

    def _build_status(self):
        self.status_device = QLabel()
        self.status_disk = QLabel()
        self.status_xruns = QLabel()
        sb = self.statusBar()
        sb.addWidget(self.status_device, 1)
        sb.addPermanentWidget(self.status_xruns)
        sb.addPermanentWidget(self.status_disk)

    # ------------------------------------------------------------ startup / settings
    def _startup(self):
        if not self.settings.get("in_device"):
            cq = ab.find_cq_device(ab.list_devices())
            if cq:
                self.settings.update(hostapi=cq.hostapi, in_device=cq.name, out_device=cq.name)
            else:
                self.settings.update(hostapi=ab.DEMO_HOSTAPI, in_device=ab.DEMO_NAME, out_device=ab.DEMO_NAME)
        self._apply_audio(self.settings.get("samplerate", 48000))
        last = self.qs.value("last_session", "")
        if last and os.path.exists(os.path.join(last, SESSION_FILE)):
            try:
                self.load_session(last)
                return
            except Exception as exc:
                QMessageBox.warning(self, APP_NAME, f"Could not open the last session:\n{exc}")
        self._create_session(self._default_name())

    def _find_device(self, name, api):
        for d in ab.list_devices():
            if d.name == name and d.hostapi == api:
                return d
        return None

    def _apply_audio(self, samplerate=None) -> bool:
        st = self.settings
        api = st.get("hostapi", ab.DEMO_HOSTAPI)
        dev = self._find_device(st.get("in_device"), api)
        out = self._find_device(st.get("out_device"), api) if api not in ("ASIO", ab.DEMO_HOSTAPI) else dev
        rate = int(samplerate or st.get("samplerate", 48000))
        if dev is None:
            self.engine.close_stream()
            self.engine.device = None
            self.status_device.setText(f"⚠ {st.get('in_device')} is not connected. Plug in the mixer, then open "
                                       "Settings.")
            return False
        ok = self.engine.configure(dev, out, rate, mix_out=(st.get("mix_l", 1) - 1, st.get("mix_r", 2) - 1),
                                   soundcheck=st.get("soundcheck", False))
        if not ok:
            self.status_device.setText(f"⚠ Could not start {dev.name} at {rate} Hz: {self.engine.stream_error}")
            return False
        mode = "virtual soundcheck (each track to its own output)" if self.engine.soundcheck else \
            f"mix on outputs {st.get('mix_l', 1)}/{st.get('mix_r', 2)}"
        self.status_device.setText(f"{dev.name} [{dev.hostapi}] · {rate} Hz · {self.engine.n_in} in / "
                                   f"{self.engine.n_out} out · {mode}")
        return True

    def open_settings(self):
        if self.engine.state != STOPPED:
            return
        dlg = SettingsDialog(self.settings, self)
        if dlg.exec():
            old_rate = self.settings.get("samplerate")
            self.settings = dlg.result_settings
            self.qs.setValue("audio", json.dumps(self.settings))
            rate = self.settings["samplerate"]
            s = self.session
            if s is not None and s.length > 0 and s.samplerate != rate:
                QMessageBox.information(self, APP_NAME,
                                        f"This session was recorded at {s.samplerate} Hz, so it keeps playing at "
                                        f"{s.samplerate} Hz. New sessions will use {rate} Hz.")
                rate = s.samplerate
            self._apply_audio(rate)
            if s is not None and s.length == 0 and self.engine.n_in != len(s.tracks):
                # empty session: rebuild tracks to match the new device
                self._create_session(s.name, folder=s.folder, replace=True)

    # ------------------------------------------------------------ sessions
    def _default_name(self) -> str:
        return "Recording " + datetime.datetime.now().strftime("%Y-%m-%d %H%M")

    def _create_session(self, name, folder=None, replace=False):
        root = self.settings.get("folder") or default_folder()
        if folder is None:
            safe = "".join(c for c in name if c not in '\\/:*?"<>|').strip() or "Recording"
            folder = os.path.join(root, safe)
            n = 2
            while os.path.exists(os.path.join(folder, SESSION_FILE)):
                folder = os.path.join(root, f"{safe} ({n})")
                n += 1
        rate = self.engine.samplerate if self.engine.ready else int(self.settings.get("samplerate", 48000))
        n_in = self.engine.n_in or 24
        s = Session.new(folder, name, rate, n_in, self.settings.get("bit_depth", "PCM_24"))
        self._set_session(s)

    def new_session(self):
        if self.engine.state != STOPPED:
            return
        name, ok = QInputDialog.getText(self, "New session", "Name (for example Sunday Service):",
                                        text=self._default_name())
        if not ok or not name.strip():
            return
        self._save()
        want = int(self.settings.get("samplerate", 48000))
        if self.engine.samplerate != want:
            self._apply_audio(want)
        self._create_session(name.strip())

    def open_session(self):
        if self.engine.state != STOPPED:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Open session", self.settings.get("folder", ""),
                                              f"GH Studio session ({SESSION_FILE})")
        if path:
            self._save()
            try:
                self.load_session(os.path.dirname(path))
            except Exception as exc:
                QMessageBox.warning(self, APP_NAME, f"Could not open the session:\n{exc}")

    def load_session(self, folder):
        s = Session.load(folder)
        if self.engine.samplerate != s.samplerate or not self.engine.ready:
            self._apply_audio(s.samplerate)
        self._set_session(s)

    def _set_session(self, s: Session):
        self.session = s
        self.engine.set_session(s)
        self.timeline.set_session(s)
        self.master.blockSignals(True)
        self.master.setValue(int(round(s.master_db * 10)))
        self.master.blockSignals(False)
        self.master_label.setText(f"{s.master_db:+.1f} dB")
        self.qs.setValue("last_session", s.folder)
        self.setWindowTitle(f"{s.name} — {APP_NAME}")
        self.live.update_names()

    def _track_names(self):
        if self.session is None:
            return {}
        return {t.input_channel: t.name for t in self.session.tracks}

    def _mark_dirty(self):
        self._dirty = True

    def _save(self):
        if self.session is not None and self._dirty:
            try:
                self.session.save()
                self._dirty = False
            except Exception as exc:
                self.statusBar().showMessage(f"Could not save the session: {exc}", 8000)

    def _autosave(self):
        if self.engine.state == STOPPED:
            self._save()

    def open_folder(self):
        if self.session:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.session.folder))

    # ------------------------------------------------------------ transport
    def go_start(self):
        if self.engine.state == RECORDING:
            return
        s = self.session
        target = s.sel_start if (self.engine.loop and s and s.sel_end > s.sel_start) else 0
        self.timeline.seek_requested(target)
        self.timeline.view.set_x0(0 if target == 0 else self.timeline.view.x0)

    def toggle_play(self):
        if self.engine.state == STOPPED:
            if not self.engine.ready:
                self._not_ready()
                return
            self._play_from = self.engine.position
            self.engine.play()
        else:
            self.engine.stop()   # pause: playhead stays where it is

    def stop(self):
        was = self.engine.state
        if was == RECORDING:
            self.statusBar().showMessage("Saving the recording…")
            QApplication.processEvents()
        self.engine.stop()
        if was == RECORDING:
            self._after_recording()
        elif was == PLAYING:
            self.timeline.seek_requested(getattr(self, "_play_from", 0))

    def toggle_record(self):
        eng = self.engine
        if eng.state == RECORDING:
            self.stop()
            return
        if eng.state == PLAYING:
            eng.stop()
        if not eng.ready:
            self._not_ready()
            return
        armed = [t for t in self.session.tracks if t.armed]
        if not armed:
            QMessageBox.information(self, APP_NAME, "Turn on R (record) for the tracks you want to record.")
            return
        if self.session.samplerate != eng.samplerate and self.session.length > 0:
            QMessageBox.warning(self, APP_NAME, "This session uses a different sample rate from the mixer. "
                                                "Start a new session to record.")
            return
        if not eng.record():
            QMessageBox.warning(self, APP_NAME, eng.last_error or "Recording could not start.")
            return
        self._save()

    def _after_recording(self):
        s = self.session
        for t in s.tracks:
            if t.file:
                p = self.engine.rec_peaks.get(id(t))
                if p is not None:
                    self.timeline.peak_cache.put(s.abspath(t.file), p)
        self.engine.rec_peaks = {}
        self.timeline.invalidate_lanes()
        self.timeline._sync_hbar()
        mins = self.engine.rec_frames / s.samplerate / 60
        msg = f"Saved {sum(1 for t in s.tracks if t.armed)} tracks ({mins:.1f} min) in {s.audio_folder}"
        if self.engine.last_error:
            msg = "⚠ " + self.engine.last_error
            QMessageBox.warning(self, APP_NAME, self.engine.last_error)
            self.engine.last_error = None
        self.statusBar().showMessage(msg, 15000)

    def toggle_loop(self, on):
        self.engine.loop = bool(on)
        s = self.session
        if on and s and s.sel_end <= s.sel_start:
            self.statusBar().showMessage("Drag on the timeline (or the ruler) to choose the part to loop.", 6000)

    def _master_changed(self, v):
        if self.session:
            self.session.master_db = v / 10
            self.master_label.setText(f"{v / 10:+.1f} dB")
            self._mark_dirty()

    def _not_ready(self):
        QMessageBox.warning(self, APP_NAME, "The audio device isn't running.\n\n"
                            f"{self.engine.stream_error or ''}\n\nCheck the USB cable and open Settings.")

    def export(self):
        if self.session is None or self.engine.state == RECORDING:
            return
        if self.session.length == 0:
            QMessageBox.information(self, APP_NAME, "Record something first.")
            return
        self._save()
        dlg = ExportDialog(self.session, self)
        if dlg.exec() and dlg.written:
            folder = os.path.dirname(dlg.written[0])
            r = QMessageBox.information(self, APP_NAME, f"Exported {len(dlg.written)} file(s) to:\n{folder}",
                                        QMessageBox.Open | QMessageBox.Ok)
            if r == QMessageBox.Open:
                QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    # ------------------------------------------------------------ timer
    def _tick(self):
        eng = self.engine
        state = eng.state
        if state != self._last_state:
            if self._last_state == PLAYING and state == STOPPED:
                eng.stop()       # reached the end: tidy up the reader
            self._update_buttons(state)
            self._last_state = state
        ins, trs, outs = eng.read_meters()
        self.timeline.update_meters(ins, trs)
        self.out_meter_l.set_level(float(outs[0]))
        self.out_meter_r.set_level(float(outs[1]))
        sr = eng.samplerate
        self.time_label.setText(fmt_time(eng.position, sr))
        if state != STOPPED:
            self.timeline.follow_playhead()
        self.timeline.update_playhead()
        if state == RECORDING:
            self._rec_ticks = getattr(self, "_rec_ticks", 0) + 1
            if self._rec_ticks % 6 == 0:     # waveforms ~5 times a second
                self.timeline.invalidate_lanes()
            self.rec_label.setText(f"● REC {fmt_time(eng.rec_frames, sr, ms=False)}")
        else:
            self.rec_label.setText("")
        if getattr(self, "_disk_ticks", 0) % 60 == 0 and self.session:
            self._update_disk()
        self._disk_ticks = getattr(self, "_disk_ticks", 0) + 1
        self.status_xruns.setText(f"Dropouts: {eng.xruns}" if eng.xruns else "")

    def _update_disk(self):
        try:
            free = shutil.disk_usage(self.session.folder).free
        except Exception:
            return
        armed = max(1, sum(1 for t in self.session.tracks if t.armed))
        bps = 3 if self.session.bit_depth == "PCM_24" else 4
        hours = free / (armed * self.engine.samplerate * bps * 3600)
        txt = f"Disk: {free / 1e9:.0f} GB free (≈{hours:.1f} h of recording)"
        self.status_disk.setText(txt)
        self.status_disk.setStyleSheet("color:#ff5050;" if hours < 1 else "")

    def _update_buttons(self, state):
        rec = state == RECORDING
        self.a_play.setText("❚❚ Pause" if state == PLAYING else "▶ Play")
        self.a_rec.setText("■ Stop recording" if rec else "● Record")
        for a in (self.a_home, self.a_play):
            a.setEnabled(not rec)

    # ------------------------------------------------------------ updates
    # ------------------------------------------------------------ shortcuts
    def _first_run_shortcuts(self):
        """The first time the Windows app runs, add it to the Desktop and Start menu."""
        if not shortcuts.available() or self.qs.value("shortcuts_made", "") == "yes":
            return
        self.qs.setValue("shortcuts_made", "yes")      # once only, even if it fails
        try:
            made = shortcuts.make()
        except Exception:
            return
        if made:
            self.statusBar().showMessage("Added GH Studio to your Desktop and Start menu.", 8000)

    def make_shortcuts(self):
        try:
            shortcuts.make()
        except Exception as e:
            QMessageBox.warning(self, APP_NAME, f"Couldn't make the shortcuts: {e}")
            return
        QMessageBox.information(self, APP_NAME, "GH Studio is on your Desktop and in the Start menu.")

    def check_updates(self, manual=False):
        if not manual:
            last = self.qs.value("update_checked", "")
            today = datetime.date.today().isoformat()
            if last == today:
                return
            self.qs.setValue("update_checked", today)
        else:
            self.statusBar().showMessage("Checking for updates…", 5000)
        updater.check_async(lambda rel, err: self._upd.done.emit(rel, err, manual))

    def _update_checked(self, rel, err, manual):
        if err is not None:
            if manual:
                QMessageBox.information(self, APP_NAME, f"Couldn't check for updates. Is the internet connected?\n\n{err}")
            return
        if rel is None or not updater.is_newer(rel.version):
            if manual:
                QMessageBox.information(self, APP_NAME, f"You have the newest GH Studio ({__version__}).")
            return
        if not manual and self.qs.value("skip_version", "") == rel.version:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Update available")
        box.setIcon(QMessageBox.Information)
        box.setText(f"GH Studio {rel.version} is available. You have {__version__}.")
        if rel.notes:
            box.setDetailedText(rel.notes)
        can_install = updater.can_self_install() and rel.asset_url
        install = box.addButton("Install and restart" if can_install else "Open download page", QMessageBox.AcceptRole)
        later = box.addButton("Later", QMessageBox.RejectRole)
        skip = box.addButton("Skip this version", QMessageBox.DestructiveRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked is skip:
            self.qs.setValue("skip_version", rel.version)
            return
        if clicked is not install:
            return
        if not can_install:
            QDesktopServices.openUrl(QUrl(rel.page))
            return
        if self.engine.state == RECORDING:
            QMessageBox.information(self, APP_NAME, "Stop recording first, then choose Updates again.")
            return
        self._download_and_install(rel)

    def _download_and_install(self, rel):
        from PySide6.QtWidgets import QProgressDialog
        dlg = QProgressDialog(f"Downloading GH Studio {rel.version}…", "Cancel", 0, 100, self)
        dlg.setWindowTitle("Update")
        dlg.setMinimumDuration(0)
        dlg.setAutoClose(False)
        state = {"done": 0, "total": 0, "path": None, "err": None, "finished": False}

        def work():
            try:
                state["path"] = updater.download(rel, progress=lambda d, t: state.update(done=d, total=t),
                                                 cancel=dlg.wasCanceled)
            except Exception as exc:
                state["err"] = exc
            state["finished"] = True

        import threading
        threading.Thread(target=work, daemon=True).start()
        while not state["finished"]:
            QApplication.processEvents()
            if state["total"]:
                dlg.setValue(int(100 * state["done"] / state["total"]))
            self.thread().msleep(30)
        dlg.close()
        if state["err"] is not None:
            if not dlg.wasCanceled():
                QMessageBox.warning(self, APP_NAME, f"The download didn't finish:\n{state['err']}")
            return
        try:
            updater.start_install(state["path"])
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Couldn't start the update:\n{exc}")
            return
        self.close()

    def closeEvent(self, e):
        if self.engine.state == RECORDING:
            r = QMessageBox.question(self, APP_NAME, "You're recording. Stop and save the recording, then close?")
            if r != QMessageBox.Yes:
                e.ignore()
                return
            self.stop()
        self.engine.close_stream()
        self.live.shutdown()
        self._dirty = True
        self._save()
        self.timeline.peak_cache.shutdown()
        self.qs.setValue("audio", json.dumps(self.settings))
        e.accept()


def apply_dark_theme(app: QApplication):
    app.setStyle("Fusion")
    pal = QPalette()
    base = QColor("#202226")
    pal.setColor(QPalette.Window, QColor("#26292e"))
    pal.setColor(QPalette.WindowText, QColor("#e8eaed"))
    pal.setColor(QPalette.Base, base)
    pal.setColor(QPalette.AlternateBase, QColor("#2b2e34"))
    pal.setColor(QPalette.ToolTipBase, QColor("#2b2e34"))
    pal.setColor(QPalette.ToolTipText, QColor("#e8eaed"))
    pal.setColor(QPalette.Text, QColor("#e8eaed"))
    pal.setColor(QPalette.Button, QColor("#33363c"))
    pal.setColor(QPalette.ButtonText, QColor("#e8eaed"))
    pal.setColor(QPalette.Highlight, QColor("#4fa3e0"))
    pal.setColor(QPalette.HighlightedText, QColor("#ffffff"))
    pal.setColor(QPalette.Disabled, QPalette.Text, QColor("#6b7078"))
    pal.setColor(QPalette.Disabled, QPalette.ButtonText, QColor("#6b7078"))
    app.setPalette(pal)
    app.setStyleSheet("QToolBar { spacing:4px; padding:4px; background:#2b2e34; border:0; }"
                      "QToolButton { padding:4px 8px; }"
                      "QLineEdit { background:#1b1d21; border:1px solid #3a3e45; border-radius:3px; padding:1px 4px; }")


def main():
    if sys.platform == "win32":
        try:   # show GH Studio's own icon on the taskbar, not Python's
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("GreaterHeights.GHStudio")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setOrganizationName("Greater Heights")
    icon = shortcuts.icon_path()
    if icon:
        app.setWindowIcon(QIcon(icon))
    apply_dark_theme(app)
    w = MainWindow()
    w.show()
    return app.exec()
