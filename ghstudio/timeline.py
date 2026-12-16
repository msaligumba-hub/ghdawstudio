"""The track area: headers on the left, waveforms on the right, ruler on top."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QScrollArea, QScrollBar, QLabel,
                               QFrame)

from .engine import AudioEngine, RECORDING
from .session import Session
from .widgets import (ViewState, PeakCache, TrackHeader, TrackLane, Ruler, HEADER_W, RULER_H,
                      TRACK_COLORS)


class Timeline(QWidget):
    session_changed = Signal()     # user changed something worth saving
    seeked = Signal()
    effects_requested = Signal(object)        # track
    track_menu_requested = Signal(object, object)   # track, global position

    def __init__(self, engine: AudioEngine, parent=None, color_for=None):
        super().__init__(parent)
        self.engine = engine
        self.color_for = color_for or (lambda ch: None)   # the colour you gave that input's fader
        self.session: Session | None = None
        self.view = ViewState()
        self.view.changed.connect(self._view_changed)
        self.peak_cache = PeakCache()
        self.peak_cache.loaded.connect(lambda _p: self.invalidate_lanes())
        self.headers: list[TrackHeader] = []
        self.lanes: list[TrackLane] = []

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        top = QHBoxLayout()
        top.setSpacing(0)
        corner = QLabel("   TRACKS")
        corner.setFixedSize(HEADER_W, RULER_H)
        corner.setStyleSheet("background:#151a21; color:#8b949e; font-weight:700; font-size:10px;"
                             " letter-spacing:1px; border-bottom:1px solid #262c36; border-right:1px solid #262c36;")
        top.addWidget(corner)
        self.ruler = Ruler(self.view, self)
        top.addWidget(self.ruler, 1)
        outer.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.rows = QWidget()
        self.rows_layout = QVBoxLayout(self.rows)
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(0)
        self.scroll.setWidget(self.rows)
        outer.addWidget(self.scroll, 1)

        bottom = QHBoxLayout()
        bottom.setContentsMargins(HEADER_W, 0, 0, 0)
        self.hbar = QScrollBar(Qt.Horizontal)
        self.hbar.valueChanged.connect(self._hbar_moved)
        bottom.addWidget(self.hbar)
        outer.addLayout(bottom)

    # ------------------------------------------------------------ setup
    def set_session(self, session: Session, keep_view: bool = False):
        self.session = session
        self.view.samplerate = session.samplerate
        for w in self.headers + self.lanes:
            w.setParent(None)
            w.deleteLater()
        self.headers, self.lanes = [], []
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
        for i, t in enumerate(session.tracks):
            color = self._color(i, t)
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            h.setSpacing(0)
            hdr = TrackHeader(t, color)
            hdr.changed.connect(self._header_changed)
            hdr.effects_requested.connect(self.effects_requested)
            hdr.menu_requested.connect(self.track_menu_requested)
            lane = TrackLane(t, color, self.view, self)
            h.addWidget(hdr)
            h.addWidget(lane, 1)
            self.rows_layout.addWidget(row)
            self.headers.append(hdr)
            self.lanes.append(lane)
        self.rows_layout.addStretch(1)
        if keep_view:
            self._view_changed()
        else:
            self.zoom_to_fit()

    def _color(self, i, t):
        """A track's own colour, else its mixer fader's colour, else one from the palette."""
        return t.color or self.color_for(t.input_channel) or TRACK_COLORS[i % len(TRACK_COLORS)]

    def recolor(self):
        """Fader colours changed on the Mixer: match the tracks to them."""
        if self.session is None:
            return
        for i, (h, lane) in enumerate(zip(self.headers, self.lanes)):
            c = self._color(i, h.track)
            h.set_color(c)
            lane.color = QColor(c)
            lane.invalidate()

    def refresh_headers(self):
        for h in self.headers:
            h.refresh()
        self.invalidate_lanes()

    # ------------------------------------------------------------ queries used by lanes/ruler
    def playhead(self) -> int:
        return self.engine.position

    def is_recording(self) -> bool:
        return self.engine.state == RECORDING

    def live_peaks(self, track):
        if self.engine.state == RECORDING:
            return self.engine.rec_peaks.get(id(track))
        return None

    def live_region(self, track):
        p = self.live_peaks(track)
        if p is None:
            return None, 0, 0
        return p, self.engine.rec_start, self.engine.rec_frames

    # ------------------------------------------------------------ interaction
    def seek_requested(self, sample: float):
        if self.engine.state == RECORDING:
            return
        self.engine.seek(int(sample))
        self.seeked.emit()
        self.update_playhead()

    def set_selection(self, a: float, b: float):
        if self.session is None:
            return
        self.session.sel_start, self.session.sel_end = int(max(0, a)), int(max(0, b))
        self.update_playhead()
        self.session_changed.emit()

    def wheel(self, e, x):
        dy = e.angleDelta().y() or e.angleDelta().x()
        if e.modifiers() & Qt.ControlModifier:
            factor = 0.8 if dy > 0 else 1.25
            self.view.set_zoom(self.view.samples_per_px * factor, anchor_x=x)
        elif e.modifiers() & Qt.ShiftModifier or e.angleDelta().x():
            self.view.set_x0(self.view.x0 - dy * self.view.samples_per_px)
        else:
            sb = self.scroll.verticalScrollBar()
            sb.setValue(sb.value() - dy)

    def zoom(self, factor: float):
        w = max(1, self.ruler.width())
        center = self.view.x_of(self.engine.position)
        if not (0 <= center <= w):
            center = w / 2
        self.view.set_zoom(self.view.samples_per_px * factor, anchor_x=center)

    def zoom_to_fit(self):
        length = self.session.length if self.session else 0
        sr = self.view.samplerate
        length = max(length, 60 * sr)   # at least one minute on screen
        w = max(400, self.ruler.width())
        self.view.x0 = 0
        self.view.set_zoom(length * 1.05 / w)

    def follow_playhead(self):
        """Keep the playhead on screen while playing or recording."""
        w = self.ruler.width()
        x = self.view.x_of(self.engine.position)
        if x > w * 0.9 or x < 0:
            self.view.set_x0(self.engine.position - w * 0.1 * self.view.samples_per_px)

    def _header_changed(self):
        self.invalidate_lanes()
        self.session_changed.emit()

    def _view_changed(self):
        self._sync_hbar()
        self.invalidate_lanes()
        self.ruler.update()

    def _sync_hbar(self):
        if self.session is None:
            return
        sr = self.view.samplerate
        total = max(self.session.length, self.engine.position, 60 * sr) + 30 * sr
        page = int(self.ruler.width() * self.view.samples_per_px / sr * 10)
        self.hbar.blockSignals(True)
        self.hbar.setRange(0, max(0, int(total / sr * 10) - page))
        self.hbar.setPageStep(max(1, page))
        self.hbar.setValue(int(self.view.x0 / sr * 10))
        self.hbar.blockSignals(False)

    def _hbar_moved(self, v):
        self.view.x0 = v * self.view.samplerate / 10
        self.invalidate_lanes()
        self.ruler.update()

    # ------------------------------------------------------------ painting
    def invalidate_lanes(self):
        for lane in self.lanes:
            lane.invalidate()

    def update_playhead(self):
        for lane in self.lanes:
            lane.update()
        self.ruler.update()

    def update_meters(self, in_peaks, track_peaks):
        eng = self.engine
        for i, hdr in enumerate(self.headers):
            t = hdr.track
            playing_track = eng.state != "stopped" and i < len(track_peaks) and not (
                eng.state == RECORDING and t.armed)
            if playing_track:
                lv = float(track_peaks[i])
            else:
                lv = float(in_peaks[t.input_channel]) if t.input_channel < len(in_peaks) else 0.0
            hdr.meter.set_level(lv)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._sync_hbar()
