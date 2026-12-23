"""GH Studio main window."""
from __future__ import annotations

import datetime
import json
import os
import shutil
import subprocess
import sys
import threading

from PySide6.QtCore import Qt, QTimer, QSettings, QUrl, QObject, Signal
from PySide6.QtCore import QSize
from PySide6.QtGui import QKeySequence, QDesktopServices, QShortcut, QIcon
from PySide6.QtWidgets import (QApplication, QMainWindow, QLabel, QFileDialog, QInputDialog,
                               QMessageBox, QWidget, QToolButton, QSizePolicy, QSlider, QHBoxLayout,
                               QVBoxLayout, QStackedWidget, QFrame, QPushButton, QButtonGroup, QMenu,
                               QDialog, QDialogButtonBox, QCheckBox, QComboBox, QFormLayout, QScrollArea,
                               QProgressDialog)

from . import __version__
from . import automix
from . import reference
from . import reaper
from . import audio_backend as ab
from .dialogs import SettingsDialog, ExportDialog
from .engine import AudioEngine, STOPPED, PLAYING, RECORDING
from .session import Session, SESSION_FILE
from .timeline import Timeline
from .mixer import MixerPage
from .scarlett import ScarlettPage
from .remote import RemoteServer, RemotePanel
from . import updater
from . import shortcuts
from . import theme
from . import edit as edit_mod
from .widgets import fmt_time, Meter

APP_NAME = "GH Studio"


VIEWS = ("Record", "Mixer", "2i2", "Scenes", "Setup")


def default_folder() -> str:
    docs = os.path.join(os.path.expanduser("~"), "Documents")
    return os.path.join(docs if os.path.isdir(docs) else os.path.expanduser("~"), "GH Studio")


class _UpdateBridge(QObject):
    done = Signal(object, object, bool)


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        scr = QApplication.primaryScreen()
        g = scr.availableGeometry() if scr else None
        start_w = min(1400, g.width() - 40) if g else 1400
        self.resize(start_w, min(860, g.height() - 60) if g else 860)
        self.qs = QSettings("Greater Heights", APP_NAME)
        self.settings = json.loads(self.qs.value("audio", "{}") or "{}")
        self.settings.setdefault("folder", default_folder())
        self.engine = AudioEngine()
        self.engine.on_recording_saved = lambda s: None
        self.session: Session | None = None
        self._last_state = STOPPED
        self._dirty = False

        self.live = MixerPage(track_names=self._track_names)
        self.timeline = Timeline(self.engine, color_for=self.live.track_color)
        self.timeline.session_changed.connect(self._mark_dirty)
        self.timeline.session_changed.connect(self.live.update_names)
        self.live.strips_recolored.connect(self.timeline.recolor)
        self.live.audio_settings_requested.connect(self.open_settings)
        self.timeline.effects_requested.connect(self.open_effects)
        self.timeline.track_menu_requested.connect(self._track_menu)
        self._fx_dialogs = {}

        central = QWidget()
        cl = QVBoxLayout(central)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        cl.addWidget(self._build_header())
        self.live.connection_changed.connect(self._connection_changed)
        self.pages = QStackedWidget()
        self.pages.addWidget(self._build_record_page())
        self.pages.addWidget(self.live)
        self.scarlett = ScarlettPage()
        self.scarlett.audio_settings_requested.connect(self.open_settings)
        self.pages.addWidget(self.scarlett)
        QTimer.singleShot(300, self.scarlett.auto_connect)
        QTimer.singleShot(800, self.live.auto_connect)
        self.remote = RemoteServer(self)
        self.live.add_setup_card(RemotePanel(self.remote))
        self.live.connection_changed.connect(self._remote_mixer_connected)
        cl.addWidget(self.pages, 1)
        self.setCentralWidget(central)
        self._build_shortcuts()
        self._build_status()
        self._apply_compact(start_w < 1400)
        last = self.qs.value("view_name", "Record") or "Record"
        self.show_view(VIEWS.index(last) if last in VIEWS else 0)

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
    def _build_header(self):
        """The top bar: logo, the four views, transport and clock, mixer status, Export and menus."""
        bar = QFrame()
        bar.setObjectName("topbar")
        bar.setFixedHeight(60)
        bar.setStyleSheet("#topbar { background:qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 #1a1f27, stop:1 #141920);"
                          " border-bottom:1px solid #262c36; }" + theme.tray_style())
        h = QHBoxLayout(bar)
        h.setContentsMargins(14, 0, 14, 0)
        h.setSpacing(10)

        logo = QLabel()
        logo.setPixmap(theme.logo_pixmap(28))
        h.addWidget(logo)
        title = self.title_label = QLabel(APP_NAME)
        title.setStyleSheet(f"font-size:15px; font-weight:700; color:{theme.TEXT};")
        h.addWidget(title)
        h.addSpacing(14)

        tray = QFrame()
        tray.setObjectName("tray")
        tray.setFixedHeight(40)
        tl = QHBoxLayout(tray)
        tl.setContentsMargins(3, 3, 3, 3)
        tl.setSpacing(2)
        self.view_group = QButtonGroup(self)
        for i, (name, tip) in enumerate([("Record", "Record and play back every channel  (Ctrl+1)"),
                                         ("Mixer", "Control the CQ's faders, mutes, pans and sends  (Ctrl+2)"),
                                         ("2i2", "Control the Focusrite Scarlett 2i2  (Ctrl+3)"),
                                         ("Scenes", "Recall scenes  (Ctrl+4)"),
                                         ("Setup", "Connect to the mixer and set up recording  (Ctrl+5)")]):
            b = QPushButton(name)
            b.setCheckable(True)
            b.setToolTip(tip)
            b.setStyleSheet(theme.segmented_style())
            b.setMinimumWidth(0)
            self.view_group.addButton(b, i)
            tl.addWidget(b)
        self.view_group.idClicked.connect(self.show_view)
        h.addWidget(tray)
        h.addStretch(1)

        def tbtn(icon_name, tip, slot, size=38):
            b = QToolButton()
            b.setIcon(theme.icon(icon_name))
            b.setIconSize(QSize(18, 18))
            b.setFixedSize(size, size)
            b.setToolTip(tip)
            b.setStyleSheet(self._tbtn_qss())
            b.clicked.connect(slot)
            h.addWidget(b)
            return b

        self.b_home = tbtn("start", "Go to start  (Home)", self.go_start)
        self.b_play = tbtn("play", "Play / pause  (Space)", self.toggle_play)
        self.b_stop = tbtn("stop", "Stop and go back to where playback started", self.stop)
        self.b_rec = QToolButton()
        self.b_rec.setFixedSize(44, 44)
        self.b_rec.setToolTip("Record the armed tracks  (Ctrl+R)")
        self.b_rec.clicked.connect(self.toggle_record)
        h.addWidget(self.b_rec)
        self.b_loop = tbtn("loop", "Loop the selected part  (L)", lambda: self.toggle_loop(self.b_loop.isChecked()))
        self.b_loop.setCheckable(True)
        self._style_rec(False)

        clock = QFrame()
        clock.setObjectName("clock")
        clock.setStyleSheet(f"#clock {{ background:{theme.INSET}; border:1px solid {theme.BORDER}; border-radius:8px; }}")
        cv = QVBoxLayout(clock)
        cv.setContentsMargins(14, 3, 14, 4)
        cv.setSpacing(0)
        top = QHBoxLayout()
        top.setSpacing(8)
        cap = QLabel("TIME")
        cap.setStyleSheet(f"color:{theme.FAINT}; font-size:9px; font-weight:700; letter-spacing:1px;")
        top.addWidget(cap)
        top.addStretch(1)
        self.rec_label = QLabel("")
        self.rec_label.setStyleSheet(f"color:{theme.REC}; font-size:9px; font-weight:800; letter-spacing:1px;")
        top.addWidget(self.rec_label)
        cv.addLayout(top)
        self.time_label = QLabel("00:00.000")
        self.time_label.setStyleSheet(f"font-family:{theme.MONO}; font-size:21px; color:#7ee787;")
        self.time_label.setMinimumWidth(130)
        cv.addWidget(self.time_label)
        h.addSpacing(6)
        h.addWidget(clock)
        h.addStretch(1)

        self.pill = QPushButton("Mixer not connected")
        self.pill.setCursor(Qt.PointingHandCursor)
        self.pill.setToolTip("Connect to the CQ-18T")
        self.pill.clicked.connect(lambda: self.show_view(VIEWS.index("Setup")))
        h.addWidget(self.pill)
        self._connection_changed(False, "Mixer not connected")

        self.b_export = QPushButton("Export")
        self.b_export.setIcon(theme.icon("export"))
        self.b_export.setToolTip("Export a stereo mix (WAV/MP3) or stems  (Ctrl+E)")
        self.b_export.clicked.connect(self.export)
        h.addWidget(self.b_export)
        gear = QToolButton()
        gear.setIcon(theme.icon("gear"))
        gear.setIconSize(QSize(17, 17))
        gear.setFixedSize(34, 34)
        gear.setToolTip("Audio and recording settings")
        gear.setStyleSheet(self._tbtn_qss())
        gear.clicked.connect(self.open_settings)
        h.addWidget(gear)
        menu_btn = QToolButton()
        menu_btn.setIcon(theme.icon("menu"))
        menu_btn.setIconSize(QSize(17, 17))
        menu_btn.setFixedSize(34, 34)
        menu_btn.setToolTip("Sessions, updates and more")
        menu_btn.setStyleSheet(self._tbtn_qss())
        menu_btn.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(menu_btn)
        m.addAction("New session…", self.new_session, QKeySequence("Ctrl+N"))
        m.addAction("Open session…", self.open_session, QKeySequence("Ctrl+O"))
        m.addAction("Import Reaper project…", self.import_reaper)
        m.addAction("Open this session's folder", self.open_folder)
        m.addSeparator()
        m.addAction("Export mix or stems…", self.export, QKeySequence("Ctrl+E"))
        m.addAction("Export matched to a reference song…", self.export_matched)
        m.addAction("Audio and recording settings…", self.open_settings)
        m.addSeparator()
        m.addAction("Check for updates", lambda: self.check_updates(manual=True))
        if shortcuts.available():
            m.addAction("Add Desktop and Start menu shortcuts", self.make_shortcuts)
        m.addSeparator()
        about = m.addAction(f"GH Studio {__version__}")
        about.setEnabled(False)
        menu_btn.setMenu(m)
        h.addWidget(menu_btn)
        return bar

    @staticmethod
    def _tbtn_qss():
        return (f"QToolButton {{ background:{theme.SURFACE_2}; border:1px solid {theme.BORDER_2}; border-radius:8px;"
                " padding:0; }"
                "QToolButton:hover { background:#252c37; }"
                f"QToolButton:checked {{ background:{theme.ACCENT}; border-color:{theme.ACCENT_HI}; }}"
                "QToolButton:disabled { background:#151a21; border-color:#20262f; }")

    def _style_rec(self, recording):
        col = "#ffffff" if recording else theme.REC
        pm = theme.dot_pixmap(col, 16) if not recording else None
        if recording:
            self.b_rec.setIcon(theme.icon("stop", "#ffffff"))
            self.b_rec.setIconSize(QSize(18, 18))
            self.b_rec.setToolTip("Stop recording  (Ctrl+R)")
            self.b_rec.setStyleSheet(f"QToolButton {{ background:{theme.REC}; border:2px solid #ff8a80;"
                                     " border-radius:22px; padding:0; } QToolButton:hover { background:#f0645c; }")
        else:
            self.b_rec.setIcon(QIcon(pm))
            self.b_rec.setIconSize(QSize(22, 22))
            self.b_rec.setToolTip("Record the armed tracks  (Ctrl+R)")
            self.b_rec.setStyleSheet(f"QToolButton {{ background:{theme.SURFACE_2}; border:1px solid {theme.BORDER_2};"
                                     " border-radius:22px; padding:0; } QToolButton:hover { background:#2a1d20;"
                                     " border-color:#7a3530; }")

    def _remote_mixer_connected(self, ok, _text):
        """Phones show every output's faders, so read them from the CQ once it's connected."""
        if ok and self.remote.running:
            self.remote.handle({"action": "refresh"})

    def _connection_changed(self, ok, text):
        self._conn = (ok, text)
        col = theme.GOOD if ok else theme.FAINT
        compact = getattr(self, "_compact", False)
        if ok:
            self.pill.setText("CQ-18T" if compact else text)
        else:
            self.pill.setText("Connect" if compact else "Mixer not connected · Connect")
        self.pill.setToolTip(text if ok else "Connect to the CQ-18T")
        self.pill.setIcon(QIcon(theme.dot_pixmap(col, 8)))
        if ok:
            qss = ("QPushButton { background:#0f2417; border:1px solid #1f5130; color:#7ee787; border-radius:15px;"
                   " padding:6px 14px; font-weight:600; } QPushButton:hover { background:#143020; }")
        else:
            qss = (f"QPushButton {{ background:{theme.SURFACE_2}; border:1px solid {theme.BORDER_2}; color:{theme.MUTED};"
                   " border-radius:15px; padding:6px 14px; font-weight:600; } QPushButton:hover { color:white; }")
        self.pill.setStyleSheet(qss)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._apply_compact(self.width() < 1400)

    def _apply_compact(self, compact):
        """On smaller screens: no title text, an icon-only Export and a shorter mixer badge."""
        if compact != getattr(self, "_compact", None):
            self._compact = compact
            self.title_label.setVisible(not compact)
            self.b_export.setText("" if compact else "Export")
            for b in self.view_group.buttons():
                b.setStyleSheet(theme.segmented_style(narrow=compact))
            self._connection_changed(*getattr(self, "_conn", (False, "Mixer not connected")))

    def _build_record_page(self):
        page = QWidget()
        v = QVBoxLayout(page)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(0)
        bar = QFrame()
        bar.setObjectName("subbar")
        bar.setFixedHeight(44)
        bar.setStyleSheet("#subbar { background:#11151b; border-bottom:1px solid #1d232c; }")
        h = QHBoxLayout(bar)
        h.setContentsMargins(14, 0, 14, 0)
        h.setSpacing(6)
        self.session_label = QLabel("")
        self.session_label.setStyleSheet(f"color:{theme.TEXT}; font-weight:700; font-size:13px;")
        h.addWidget(self.session_label)
        h.addSpacing(10)
        for icon_name, tip, slot in (("zoom-out", "Zoom out  (Ctrl+-)", lambda: self.timeline.zoom(1.5)),
                                     ("zoom-in", "Zoom in  (Ctrl+=)", lambda: self.timeline.zoom(1 / 1.5)),
                                     ("fit", "Show the whole recording  (Ctrl+0)", self.timeline.zoom_to_fit)):
            b = QToolButton()
            b.setIcon(theme.icon(icon_name, theme.MUTED))
            b.setIconSize(QSize(15, 15))
            b.setFixedSize(30, 28)
            b.setStyleSheet(self._tbtn_qss())
            b.setToolTip(tip)
            b.clicked.connect(slot)
            h.addWidget(b)
        h.addSpacing(10)
        self.tracks_btn = QPushButton(" Tracks")
        self.tracks_btn.setIcon(theme.icon("plus", theme.TEXT_2))
        self.tracks_btn.setIconSize(QSize(13, 13))
        self.tracks_btn.setFixedHeight(28)
        self.tracks_btn.setToolTip("Add or remove recording tracks and pick which inputs to record")
        m = QMenu(self.tracks_btn)
        m.addAction("Add a track…", self.add_track)
        m.addAction("Choose inputs to record…", self.choose_inputs)
        self.tracks_btn.setMenu(m)
        h.addWidget(self.tracks_btn)
        self.edit_btn = QPushButton(" Edit")
        self.edit_btn.setIcon(theme.icon("cut", theme.TEXT_2))
        self.edit_btn.setIconSize(QSize(13, 13))
        self.edit_btn.setFixedHeight(28)
        self.edit_btn.setToolTip("Cut, change the volume of, and fade the recordings")
        em = QMenu(self.edit_btn)
        self._edit_actions = {}
        for key_, text, seq, slot in (
                ("split", "Split at the playhead", "S", self.edit_split),
                ("delete", "Delete the selected part", "Delete", self.edit_delete),
                ("keep", "Keep only the selected part", "", self.edit_keep),
                (None, None, None, None),
                ("volume", "Change volume…", "Ctrl+G", self.edit_volume),
                ("fade_in", "Fade in over the selected part", "", lambda: self.edit_fade("in")),
                ("fade_out", "Fade out over the selected part", "", lambda: self.edit_fade("out")),
                (None, None, None, None),
                ("undo", "Undo", "Ctrl+Z", self.edit_undo),
                ("redo", "Redo", "Ctrl+Y", self.edit_redo),
                (None, None, None, None),
                ("reset", "Undo all edits on these tracks…", "", self.edit_reset)):
            if key_ is None:
                em.addSeparator()
                continue
            a = em.addAction(text, slot)
            if seq:
                a.setShortcut(QKeySequence(seq))
                a.setShortcutContext(Qt.WidgetShortcut)   # the window shortcuts below do the work
            self._edit_actions[key_] = a
        em.aboutToShow.connect(self._update_edit_menu)
        self.edit_btn.setMenu(em)
        h.addWidget(self.edit_btn)
        self.names_btn = QPushButton(" Use mixer names")
        self.names_btn.setFixedHeight(28)
        self.names_btn.setToolTip("Name these tracks after the faders you named on the Mixer tab. "
                                  "Renaming a track later does not change the mixer.")
        self.names_btn.clicked.connect(self.use_mixer_names)
        h.addWidget(self.names_btn)
        self.automix_btn = QPushButton(" Auto mix")
        self.automix_btn.setFixedHeight(28)
        self.automix_btn.setToolTip("Set levels, pan and effects for every recorded track. You can undo it.")
        self.automix_btn.clicked.connect(self.auto_mix)
        h.addWidget(self.automix_btn)
        h.addStretch(1)
        hint = QLabel("Click a track to pick it · drag across tracks to select a part · S splits, Delete cuts")
        hint.setObjectName("hint")
        hint.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        hint.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        h.addWidget(hint)
        h.addSpacing(14)
        ml = QLabel("MASTER")
        ml.setStyleSheet(f"color:{theme.MUTED}; font-size:10px; font-weight:700; letter-spacing:1px;")
        h.addWidget(ml)
        self.master = QSlider(Qt.Horizontal)
        self.master.setRange(-300, 60)
        self.master.setFixedWidth(130)
        self.master.setToolTip("Master volume for playback and export (double-click for 0 dB)")
        self.master.valueChanged.connect(self._master_changed)
        self.master.mouseDoubleClickEvent = lambda e: self.master.setValue(0)
        h.addWidget(self.master)
        self.master_label = QLabel("0.0 dB")
        self.master_label.setFixedWidth(56)
        self.master_label.setStyleSheet(f"font-family:{theme.MONO}; color:{theme.TEXT_2}; font-size:11px;")
        h.addWidget(self.master_label)
        self.out_meter_l = Meter(width=7)
        self.out_meter_r = Meter(width=7)
        self.out_meter_l.setFixedHeight(28)
        self.out_meter_r.setFixedHeight(28)
        h.addWidget(self.out_meter_l)
        h.addWidget(self.out_meter_r)
        v.addWidget(bar)
        v.addWidget(self.timeline, 1)
        return page

    def _build_shortcuts(self):
        def key(seq, slot):
            QShortcut(QKeySequence(seq), self, activated=slot)

        key("Space", self.toggle_play)
        key("Home", self.go_start)
        key("Ctrl+R", self.toggle_record)
        key("L", lambda: (self.b_loop.toggle(), self.toggle_loop(self.b_loop.isChecked())))
        key("Ctrl+N", self.new_session)
        key("Ctrl+O", self.open_session)
        key("Ctrl+E", self.export)
        key("Ctrl+-", lambda: self.timeline.zoom(1.5))
        key("Ctrl+=", lambda: self.timeline.zoom(1 / 1.5))
        key("Ctrl+0", self.timeline.zoom_to_fit)
        key("S", self.edit_split)
        key("Delete", self.edit_delete)
        key("Backspace", self.edit_delete)
        key("Ctrl+G", self.edit_volume)
        key("Ctrl+Z", self.edit_undo)
        key("Ctrl+Y", self.edit_redo)
        key("Ctrl+Shift+Z", self.edit_redo)
        for i in range(len(VIEWS)):
            key(f"Ctrl+{i + 1}", lambda i=i: self.show_view(i))

    def show_view(self, i):
        """The top bar's views, in VIEWS order."""
        self.view_group.button(i).setChecked(True)
        name = VIEWS[i]
        if name == "Record":
            self.pages.setCurrentIndex(0)
        elif name == "2i2":
            self.pages.setCurrentWidget(self.scarlett)
        else:
            self.pages.setCurrentIndex(1)
            self.live.show_section({"Mixer": "mixer", "Scenes": "scenes", "Setup": "setup"}[name])
        self.qs.setValue("view_name", name)

    def _build_status(self):
        sb = self.statusBar()
        sb.setSizeGripEnabled(False)
        self.status_state = QLabel()
        self.status_device = QLabel()
        self.status_disk = QLabel()
        self.status_xruns = QLabel()
        self.status_version = QLabel(f"GH Studio {__version__}")
        for w in (self.status_state, self.status_device, self.status_disk, self.status_xruns, self.status_version):
            w.setStyleSheet(f"color:{theme.FAINT}; padding:0 8px; font-size:11px;")
        self.status_device.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        sb.addWidget(self.status_state)
        sb.addWidget(self.status_device, 1)
        sb.addPermanentWidget(self.status_xruns)
        sb.addPermanentWidget(self.status_disk)
        sb.addPermanentWidget(self.status_version)

    def _update_state_label(self):
        eng = self.engine
        s = self.session
        armed = sum(1 for t in s.tracks if t.armed) if s else 0
        if eng.state == RECORDING:
            dot, text = theme.REC, f"<b style='color:{theme.REC}'>Recording</b> · {armed} tracks"
        elif eng.state == PLAYING:
            dot, text = theme.ACCENT_HI, f"<b style='color:{theme.TEXT_2}'>Playing</b>"
        elif eng.ready:
            dot, text = theme.GOOD, f"<b style='color:{theme.TEXT_2}'>Ready to record</b> · {armed} tracks armed"
        else:
            dot, text = theme.WARN, f"<b style='color:{theme.WARN}'>Audio not running</b>"
        html = f"<span style='color:{dot}'>●</span>&nbsp; {text}"
        if html != getattr(self, "_state_html", None):
            self._state_html = html
            self.status_state.setText(html)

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
        self.status_device.setText(f"{dev.name} · {rate / 1000:g} kHz · {self.engine.n_in} in / "
                                   f"{self.engine.n_out} out · {mode}")
        self.status_device.setToolTip(f"{dev.name} [{dev.hostapi}]")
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

    def import_reaper(self):
        if self.engine.state != STOPPED:
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import Reaper project", self.qs.value("reaper_dir", ""),
                                              "Reaper project (*.rpp)")
        if not path:
            return
        self.qs.setValue("reaper_dir", os.path.dirname(path))
        root = self.settings.get("folder") or default_folder()
        safe = os.path.splitext(os.path.basename(path))[0]
        folder, n = os.path.join(root, safe), 2
        while os.path.exists(os.path.join(folder, SESSION_FILE)):
            folder, n = os.path.join(root, f"{safe} ({n})"), n + 1
        self._save()
        try:
            session, notes = reaper.import_project(path, folder)
            self.load_session(session.folder)
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Could not import the project:\n{exc}")
            return
        text = (f"Imported {len(session.tracks)} tracks. The audio stays where it is, so keep that drive "
                "connected. Tracks are not armed for recording.")
        QMessageBox.information(self, APP_NAME, text + ("\n\n" + "\n".join(notes[:10]) if notes else ""))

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
        for dlg in list(self._fx_dialogs.values()):
            dlg.close()
        self._fx_dialogs.clear()
        self._undo, self._redo = [], []
        self.session = s
        self.engine.set_session(s)
        self.timeline.set_session(s)
        self.master.blockSignals(True)
        self.master.setValue(int(round(s.master_db * 10)))
        self.master.blockSignals(False)
        self.master_label.setText(f"{s.master_db:+.1f} dB")
        self.qs.setValue("last_session", s.folder)
        self.setWindowTitle(f"{s.name} — {APP_NAME}")
        self.session_label.setText(s.name)
        self.session_label.setToolTip(s.folder)
        self.live.update_names()

    def _track_names(self):
        if self.session is None:
            return {}
        return {t.input_channel: t.name for t in self.session.tracks}

    # ------------------------------------------------------------ tracks
    def _n_inputs(self) -> int:
        return self.engine.n_in if self.engine.ready and self.engine.n_in else 24

    def _mixer_name(self, ch):
        st = self.live.strips.get(f"ip{ch + 1}") if ch < 16 else None
        return st.custom_name.strip() if st is not None and st.custom_name else None

    def use_mixer_names(self):
        """Copy the Mixer tab's fader names onto the tracks. One way: the mixer is never changed."""
        if not self._can_edit_tracks():
            return
        todo = [(t, self._mixer_name(t.input_channel)) for t in self.session.tracks]
        todo = [(t, n[:40]) for t, n in todo if n and n[:40] != t.name]
        if not todo:
            QMessageBox.information(self, APP_NAME, "The tracks already match the names on the Mixer tab "
                                    "(or no fader there has a name yet).")
            return
        lines = "\n".join(f"{t.name}  →  {n}" for t, n in todo[:12]) + ("\n…" if len(todo) > 12 else "")
        if QMessageBox.question(self, APP_NAME, f"Name {len(todo)} track(s) after the mixer?\n\n{lines}\n\n"
                                "Only the tracks change. The mixer's names stay as they are.") != QMessageBox.Yes:
            return
        for t, n in todo:
            t.name = n
        self._tracks_edited()

    def auto_mix(self):
        """Ask what each recorded track is, then mix by rules (see automix.py)."""
        if not self._can_edit_tracks():
            return
        s = self.session
        if not automix.recorded(s):
            QMessageBox.information(self, APP_NAME, "Nothing is recorded in this session yet.")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Auto mix")
        v = QVBoxLayout(dlg)
        note = QLabel("Check what each track is, then press Mix.\n"
                      "This replaces their faders, pan, EQ, compressor and reverb.")
        note.setWordWrap(True)
        v.addWidget(note)
        form = QFormLayout()
        combos = {}
        for i, t in enumerate(s.tracks):
            if t.file and t.length > 0:
                c = QComboBox()
                c.addItems(automix.ROLES)
                c.setCurrentText(automix.guess_role(t.name))
                form.addRow(t.name, c)
                combos[i] = c
        body = QWidget()
        body.setLayout(form)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(body)
        v.addWidget(scroll)
        sections = QCheckBox("Level each section (raise quiet parts, ease loud ones)")
        sections.setChecked(True)
        v.addWidget(sections)
        solos = QCheckBox("Bring up guitar solos (Lead Guitar, while nobody sings)")
        solos.setChecked(True)
        v.addWidget(solos)
        box = QDialogButtonBox(QDialogButtonBox.Cancel)
        box.addButton("Mix", QDialogButtonBox.AcceptRole)
        box.accepted.connect(dlg.accept)
        box.rejected.connect(dlg.reject)
        undo_btn = box.addButton("Undo auto mix", QDialogButtonBox.ResetRole)
        undo_btn.setEnabled(automix.can_undo(s))
        undo_btn.clicked.connect(lambda: dlg.done(2))
        v.addWidget(box)
        dlg.resize(380, 560)
        result = dlg.exec()
        if result == 2:
            if automix.undo(s):
                self._mix_changed("Auto mix undone.")
            else:
                QMessageBox.warning(self, APP_NAME, "Couldn't read the saved settings, so nothing changed.")
            return
        if result != QDialog.Accepted:
            return
        roles = [combos[i].currentText() if i in combos else "Mute" for i in range(len(s.tracks))]
        bar = QProgressDialog("Listening to the levels and mixing…", "", 0, 100, self)
        bar.setCancelButton(None)
        bar.setWindowModality(Qt.ApplicationModal)
        bar.setMinimumDuration(0)

        def progress(x):
            bar.setValue(min(99, int(x * 100)))
            QApplication.processEvents()

        try:
            progress(0)
            automix.apply(s, automix.plan_mix(s, roles, progress, sections.isChecked(), solos.isChecked()))
        except Exception as exc:
            QMessageBox.warning(self, APP_NAME, f"Auto mix didn't finish, so nothing changed.\n\n{exc}")
            return
        finally:
            bar.close()
        self._mix_changed("Auto mix done. To go back, press Auto mix, then Undo auto mix.")

    def _mix_changed(self, msg):
        self._undo, self._redo = [], []        # Ctrl+Z history is from before the mix
        for dlg in list(self._fx_dialogs.values()):
            dlg.close()
        self._fx_dialogs.clear()
        self.master.blockSignals(True)
        self.master.setValue(int(round(self.session.master_db * 10)))
        self.master.blockSignals(False)
        self.master_label.setText(f"{self.session.master_db:+.1f} dB")
        self._tracks_edited()
        self.statusBar().showMessage(msg, 10000)

    def _can_edit_tracks(self) -> bool:
        if self.session is None:
            return False
        if self.engine.state != STOPPED:
            QMessageBox.information(self, APP_NAME, "Stop playback or recording first, then change the tracks.")
            return False
        return True

    def _tracks_edited(self):
        self.engine.tracks_changed()
        self.timeline.set_session(self.session, keep_view=True)
        self._dirty = True
        self._save()
        self.live.update_names()
        self._update_state_label()

    def add_track(self):
        if not self._can_edit_tracks():
            return
        used = {t.input_channel for t in self.session.tracks}
        n = self._n_inputs()
        free = [ch for ch in range(n) if ch not in used]
        items = [f"Input {ch + 1}" + (f" · {self._mixer_name(ch)}" if self._mixer_name(ch) else "")
                 for ch in range(n)]
        start = free[0] if free else 0
        item, ok = QInputDialog.getItem(self, "Add a track", "Record from:", items, start, False)
        if not ok:
            return
        ch = items.index(item)
        t = self.session.add_track(ch, self._mixer_name(ch))
        if ch in used:
            t.name = f"{t.name} 2"
        self._tracks_edited()

    def choose_inputs(self):
        if not self._can_edit_tracks():
            return
        from .dialogs import InputsDialog
        n = self._n_inputs()
        used = {t.input_channel for t in self.session.tracks}
        names = {ch: (self._mixer_name(ch) or "") for ch in range(n)}
        dlg = InputsDialog(n, used, names, self)
        if not dlg.exec():
            return
        want = dlg.selected()
        drop = [t for t in self.session.tracks if t.input_channel not in want]
        recorded = [t for t in drop if t.file or t.old_takes]
        if recorded:
            names_txt = ", ".join(t.name for t in recorded[:6]) + ("…" if len(recorded) > 6 else "")
            if QMessageBox.question(
                    self, "Remove tracks",
                    f"{len(recorded)} of the tracks you unticked have recordings ({names_txt}).\n\n"
                    "Remove them from this session? Their WAV files stay in the session's Audio folder.") \
                    != QMessageBox.Yes:
                return
        for t in drop:
            self._close_fx(t)
            self.session.remove_track(t)
        for ch in sorted(want - used):
            self.session.add_track(ch, self._mixer_name(ch))
        self._tracks_edited()

    def _track_menu(self, track, pos):
        m = QMenu(self)
        m.addAction("Effects…", lambda: self.open_effects(track))
        m.addAction("Rename…", lambda: self._rename_track(track))
        sub = m.addMenu("Record from input")
        for ch in range(self._n_inputs()):
            a = sub.addAction(f"Input {ch + 1}", lambda ch=ch: self._set_track_input(track, ch))
            a.setCheckable(True)
            a.setChecked(ch == track.input_channel)
        if edit_mod.is_edited(track):
            m.addAction("Undo all edits on this track…", lambda: self._reset_track_edits(track))
        m.addSeparator()
        m.addAction("Remove track…", lambda: self._remove_track(track))
        m.exec(pos)

    def _reset_track_edits(self, track):
        if self.engine.state == RECORDING:
            return
        if QMessageBox.question(self, "Undo all edits",
                                f"Put “{track.name}” back to the recording as it was made?\n\n"
                                "You can still press Ctrl+Z afterwards.") != QMessageBox.Yes:
            return
        self._apply_edit([track], edit_mod.reset, "Removed all edits")

    def _rename_track(self, track):
        if not self._can_edit_tracks():
            return
        name, ok = QInputDialog.getText(self, "Rename track", "Track name:", text=track.name)
        if ok and name.strip():
            track.name = name.strip()[:40]
            self._tracks_edited()

    def _set_track_input(self, track, ch):
        if not self._can_edit_tracks() or ch == track.input_channel:
            return
        track.input_channel = ch
        track.output_channel = ch
        self.session.tracks.sort(key=lambda t: t.input_channel)
        self._tracks_edited()

    def _remove_track(self, track):
        if not self._can_edit_tracks():
            return
        extra = ("\n\nIts recordings stay in the session's Audio folder." if (track.file or track.old_takes)
                 else "")
        if QMessageBox.question(self, "Remove track", f"Remove the track “{track.name}”?{extra}") \
                != QMessageBox.Yes:
            return
        self._close_fx(track)
        self.session.remove_track(track)
        self._tracks_edited()

    # ------------------------------------------------------------ editing recordings
    def _edit_targets(self, need_selection=False):
        """The picked tracks (all when none is picked), or None if editing isn't possible now."""
        if self.session is None or self.pages.currentIndex() != 0:
            return None
        if self.engine.state == RECORDING:
            self.statusBar().showMessage("Stop recording first, then edit.", 5000)
            return None
        s = self.session
        if need_selection and s.sel_end <= s.sel_start:
            self.statusBar().showMessage("Drag across the tracks to select the part first.", 6000)
            return None
        tracks = [t for t in self.timeline.picked_tracks() if t.file and t.length > 0]
        if not tracks:
            self.statusBar().showMessage("There's no recording on the picked tracks.", 5000)
            return None
        return tracks

    def _apply_edit(self, tracks, fn, done_msg):
        before = edit_mod.snapshot(self.session.tracks)
        changed = [t for t in tracks if fn(t)]
        if not changed:
            self.statusBar().showMessage("Nothing to change there.", 5000)
            return False
        self._undo.append(before)
        del self._undo[:-100]
        self._redo.clear()
        self._edits_done(f"{done_msg} on {self._count(changed)}.")
        return True

    def _count(self, tracks):
        return tracks[0].name if len(tracks) == 1 else f"{len(tracks)} tracks"

    def _edits_done(self, msg):
        self.engine.edits_changed()
        self.timeline.invalidate_lanes()
        self.timeline._sync_hbar()
        self._dirty = True
        self._save()
        self.statusBar().showMessage(msg + "  (Ctrl+Z undoes it)", 8000)

    def edit_split(self):
        tracks = self._edit_targets()
        if tracks:
            pos = self.engine.position
            self._apply_edit(tracks, lambda t: edit_mod.split(t, pos), "Split")

    def edit_delete(self):
        tracks = self._edit_targets(need_selection=True)
        if tracks:
            a, b = self.session.sel_start, self.session.sel_end
            self._apply_edit(tracks, lambda t: edit_mod.delete_range(t, a, b), "Deleted the selected part")

    def edit_keep(self):
        tracks = self._edit_targets(need_selection=True)
        if tracks:
            a, b = self.session.sel_start, self.session.sel_end
            self._apply_edit(tracks, lambda t: edit_mod.keep_range(t, a, b), "Kept only the selected part")

    def edit_fade(self, kind):
        tracks = self._edit_targets(need_selection=True)
        if tracks:
            a, b = self.session.sel_start, self.session.sel_end
            self._apply_edit(tracks, lambda t: edit_mod.fade(t, a, b, kind),
                             "Faded in" if kind == "in" else "Faded out")

    def edit_volume(self):
        tracks = self._edit_targets()
        if not tracks:
            return
        s = self.session
        part = s.sel_end > s.sel_start
        where = "the selected part of " if part else "all of "
        db, ok = QInputDialog.getDouble(
            self, "Change volume",
            f"Turn {where}{self._count(tracks)} up or down by (dB).\n"
            "+6 dB is about twice as loud, -6 dB about half.", 3.0, -24.0, 24.0, 1)
        if not ok or db == 0:
            return
        a, b = (s.sel_start, s.sel_end) if part else (None, None)
        self._apply_edit(tracks, lambda t: edit_mod.change_gain(t, db, a, b), f"Volume {db:+.1f} dB")

    def edit_reset(self):
        tracks = self._edit_targets()
        if not tracks:
            return
        tracks = [t for t in tracks if edit_mod.is_edited(t)]
        if not tracks:
            self.statusBar().showMessage("Those tracks have no edits.", 5000)
            return
        if QMessageBox.question(self, "Undo all edits",
                                f"Put {self._count(tracks)} back to the recording as it was made?\n\n"
                                "You can still press Ctrl+Z afterwards.") != QMessageBox.Yes:
            return
        self._apply_edit(tracks, edit_mod.reset, "Removed all edits")

    def edit_undo(self):
        if self.session is None or self.engine.state == RECORDING or not self._undo \
                or self.pages.currentIndex() != 0:
            return
        self._redo.append(edit_mod.snapshot(self.session.tracks))
        edit_mod.restore(self._undo.pop())
        self._edits_done("Undone.")

    def edit_redo(self):
        if self.session is None or self.engine.state == RECORDING or not self._redo \
                or self.pages.currentIndex() != 0:
            return
        self._undo.append(edit_mod.snapshot(self.session.tracks))
        edit_mod.restore(self._redo.pop())
        self._edits_done("Redone.")

    def _update_edit_menu(self):
        s = self.session
        sel = bool(s and s.sel_end > s.sel_start)
        for k in ("delete", "keep", "fade_in", "fade_out"):
            self._edit_actions[k].setEnabled(sel)
        self._edit_actions["undo"].setEnabled(bool(self._undo))
        self._edit_actions["redo"].setEnabled(bool(self._redo))
        picked = self.timeline.picked_tracks() if s else []
        n = "all tracks" if s and len(picked) == len(s.tracks) else self._count(picked) if picked else "no tracks"
        self._edit_actions["volume"].setText(f"Change volume of {'the selected part' if sel else 'the recording'}…")
        self.edit_btn.setToolTip(f"Edits apply to {n}. Click a track's name area to pick it, "
                                 "Ctrl+click to pick more.")

    # ------------------------------------------------------------ effects
    def open_effects(self, track):
        from .fxdialog import EffectsDialog
        dlg = self._fx_dialogs.get(id(track))
        if dlg is not None:
            dlg.show()
            dlg.raise_()
            dlg.activateWindow()
            return
        i = self.session.tracks.index(track) if self.session and track in self.session.tracks else 0
        color = self.timeline._color(i, track)
        dlg = EffectsDialog(track, color, self.session.samplerate if self.session else 48000, self)
        dlg.setAttribute(Qt.WA_DeleteOnClose)
        dlg.changed.connect(self._fx_changed)
        dlg.destroyed.connect(lambda *_ , k=id(track): self._fx_dialogs.pop(k, None))
        self._fx_dialogs[id(track)] = dlg
        dlg.show()

    def _fx_changed(self, track):
        self._dirty = True
        for h in self.timeline.headers:
            if h.track is track:
                h.refresh_fx()

    def _close_fx(self, track):
        dlg = self._fx_dialogs.pop(id(track), None)
        if dlg is not None:
            dlg.close()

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
        self._undo, self._redo = [], []        # earlier edits belong to the earlier takes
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

    def export_matched(self):
        """Export the mix with the loudness, tone and width of a song the user picks."""
        s = self.session
        if s is None or self.engine.state == RECORDING:
            return
        if s.length == 0:
            QMessageBox.information(self, APP_NAME, "Record something first.")
            return
        qs = QSettings()
        ref, _ = QFileDialog.getOpenFileName(self, "Pick the song to sound like", qs.value("reference_song", "") or "",
                                             "Songs (*.mp3 *.wav *.flac *.ogg)")
        if not ref:
            return
        qs.setValue("reference_song", ref)
        self._save()
        out = os.path.join(s.folder, "Exports", f"{os.path.basename(s.folder)} matched")
        result = {}

        def work():
            try:
                os.makedirs(os.path.dirname(out), exist_ok=True)
                result["files"] = reference.match(s, ref, out)
            except Exception as exc:
                result["error"] = str(exc) or type(exc).__name__

        bar = QProgressDialog("Matching your mix to the song. A full service takes a few minutes…", "", 0, 0, self)
        bar.setCancelButton(None)
        bar.setWindowModality(Qt.ApplicationModal)
        bar.setMinimumDuration(0)
        bar.show()
        thread = threading.Thread(target=work, daemon=True)
        thread.start()
        while thread.is_alive():
            QApplication.processEvents()
            thread.join(0.03)
        bar.close()
        if "error" in result:
            QMessageBox.warning(self, APP_NAME, f"Couldn't match to that song.\n\n{result['error']}")
            return
        r = QMessageBox.information(self, APP_NAME, f"Saved WAV and MP3 to:\n{os.path.dirname(out)}",
                                    QMessageBox.Open | QMessageBox.Ok)
        if r == QMessageBox.Open:
            QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(out)))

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
        self.remote.feed_levels(ins, trs)
        self._remote_ticks = getattr(self, "_remote_ticks", 0) + 1
        if self._remote_ticks % 2 == 0 and self.remote.wanted():
            self.remote.refresh_snapshot()
        cq_audio = eng.ready and eng.device is not None and not eng.device.is_demo
        self.live.set_input_levels(ins if cq_audio else None)
        self.live.set_output_levels(ins if cq_audio else None)
        if self.pages.currentWidget() is self.scarlett:
            fr_audio = cq_audio and any(k in eng.device.name.lower() for k in ("focusrite", "scarlett", "2i2"))
            self.scarlett.set_input_levels(ins if fr_audio else None)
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
        if self._disk_ticks_safe() % 10 == 0:
            self._update_state_label()
        if getattr(self, "_disk_ticks", 0) % 60 == 0 and self.session:
            self._update_disk()
        self._disk_ticks = getattr(self, "_disk_ticks", 0) + 1
        self.status_xruns.setText(f"Dropouts: {eng.xruns}" if eng.xruns else "")

    def _disk_ticks_safe(self):
        return getattr(self, "_disk_ticks", 0)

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
        self.status_disk.setStyleSheet(f"color:{theme.REC if hours < 1 else theme.FAINT}; padding:0 8px; font-size:11px;")

    def _update_buttons(self, state):
        rec = state == RECORDING
        self.b_play.setIcon(theme.icon("pause" if state == PLAYING else "play"))
        self._style_rec(rec)
        for b in (self.b_home, self.b_play):
            b.setEnabled(not rec)
        self._update_state_label()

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
        self.remote.stop()
        self.engine.close_stream()
        self.live.shutdown()
        self.scarlett.shutdown()
        self._dirty = True
        self._save()
        self.timeline.peak_cache.shutdown()
        self.qs.setValue("audio", json.dumps(self.settings))
        e.accept()


def apply_dark_theme(app: QApplication):
    theme.apply(app)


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
