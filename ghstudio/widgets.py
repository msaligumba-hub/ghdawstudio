"""Track headers, waveform lanes, ruler and meters."""
from __future__ import annotations

import math
import os
import threading

import numpy as np
from PySide6.QtCore import Qt, Signal, QObject, QPointF, QRectF, QSize
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF, QPixmap, QFont, QBrush
from PySide6.QtWidgets import (QWidget, QFrame, QHBoxLayout, QVBoxLayout, QLineEdit, QLabel,
                               QPushButton, QSlider, QSizePolicy, QToolButton)

from .peaks import Peaks, build_peaks, peaks_path
from .session import Session, Track

HEADER_W = 360
ROW_H = 66
RULER_H = 30

TRACK_COLORS = ["#4fa3e0", "#e0844f", "#7bc46a", "#c86ad0", "#e0c34f", "#4fd0c3",
                "#e05f6f", "#8f8fe8"]


def fmt_time(samples: float, sr: int, ms: bool = True) -> str:
    t = max(0.0, samples / sr)
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    if ms:
        return f"{h:d}:{m:02d}:{s:06.3f}" if h else f"{m:02d}:{s:06.3f}"
    return f"{h:d}:{m:02d}:{int(s):02d}" if h else f"{m:02d}:{int(s):02d}"


class ViewState(QObject):
    """Shared horizontal view: zoom and scroll, in samples."""
    changed = Signal()

    def __init__(self):
        super().__init__()
        self.samples_per_px = 4800.0
        self.x0 = 0.0
        self.samplerate = 48000

    def x_of(self, sample: float) -> float:
        return (sample - self.x0) / self.samples_per_px

    def sample_at(self, x: float) -> float:
        return self.x0 + x * self.samples_per_px

    def set_zoom(self, spp: float, anchor_x: float | None = None):
        spp = max(32.0, min(spp, 2_000_000.0))
        if anchor_x is not None:
            anchor = self.sample_at(anchor_x)
            self.samples_per_px = spp
            self.x0 = max(0.0, anchor - anchor_x * spp)
        else:
            self.samples_per_px = spp
        self.changed.emit()

    def set_x0(self, x0: float):
        self.x0 = max(0.0, x0)
        self.changed.emit()


class PeakCache(QObject):
    """Loads waveform overviews for recorded files in the background."""
    loaded = Signal(str)

    def __init__(self):
        super().__init__()
        self._peaks: dict[str, Peaks] = {}
        self._loading: set[str] = set()
        self._stop = threading.Event()

    def get(self, path: str) -> Peaks | None:
        p = self._peaks.get(path)
        if p is None and path not in self._loading and os.path.exists(path):
            self._loading.add(path)
            threading.Thread(target=self._load, args=(path,), daemon=True).start()
        return p

    def put(self, path: str, peaks: Peaks):
        self._peaks[path] = peaks

    def _load(self, path: str):
        try:
            self._peaks[path] = build_peaks(path, stop=self._stop)
        except Exception:
            pass
        finally:
            self._loading.discard(path)
            self.loaded.emit(path)

    def shutdown(self):
        self._stop.set()


class Meter(QWidget):
    """Vertical peak meter with hold and clip light (-60..0 dBFS)."""

    def __init__(self, parent=None, width=10):
        super().__init__(parent)
        self.setFixedWidth(width)
        self.level = 0.0
        self.hold = 0.0
        self.hold_count = 0
        self.clip = False

    def set_level(self, peak: float):
        db = 20 * math.log10(peak) if peak > 1e-6 else -120
        lv = max(0.0, min(1.0, (db + 60) / 60))
        self.level = max(lv, self.level - 0.04)   # smooth fall
        if lv >= self.hold:
            self.hold, self.hold_count = lv, 30
        elif self.hold_count > 0:
            self.hold_count -= 1
        else:
            self.hold = max(0.0, self.hold - 0.02)
        if peak >= 0.999:
            self.clip = True
        self.update()

    def mousePressEvent(self, e):
        self.clip = False
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#07090c"))
        top = 4
        mh = h - top
        lh = int(mh * self.level)
        # green up to -12 dB, amber to -3 dB, red above
        lo = 0.0
        for frac, col in ((0.8, "#3fb950"), (0.95, "#d29922"), (1.0, "#e5534b")):
            a, b = lo, min(frac, self.level)
            if b > a:
                y0 = h - int(mh * b)
                y1 = h - int(mh * a)
                p.fillRect(1, y0, w - 2, y1 - y0, QColor(col))
            lo = frac
        if self.hold > 0:
            y = h - int(mh * self.hold)
            p.fillRect(1, y, w - 2, 2, QColor("#e3b341"))
        p.fillRect(0, 0, w, 3, QColor("#ff3030" if self.clip else "#262c36"))


class TrackHeader(QFrame):
    changed = Signal()          # anything the user changed (save the session)
    selected = Signal(object)
    effects_requested = Signal(object)     # track
    menu_requested = Signal(object, object)  # track, global position

    def __init__(self, track: Track, color: str, parent=None):
        super().__init__(parent)
        self.track = track
        self.setFixedWidth(HEADER_W)
        self.setFixedHeight(ROW_H)
        self.setObjectName("trackHeader")
        outer = QHBoxLayout(self)
        outer.setContentsMargins(10, 6, 8, 6)
        outer.setSpacing(8)

        col = QVBoxLayout()
        col.setSpacing(5)
        top = QHBoxLayout()
        top.setSpacing(5)
        self.inp = QLabel(f"{track.input_channel + 1}")
        self.inp.setMinimumWidth(22)
        self.inp.setAlignment(Qt.AlignCenter)
        self.inp.setToolTip("Mixer USB channel this track records from")
        top.addWidget(self.inp)
        self.name = QLineEdit(track.name)
        self.name.setToolTip("Track name (for example Kick, Bass, Pastor mic)")
        self.name.setStyleSheet("QLineEdit { background:transparent; border:1px solid transparent; border-radius:5px;"
                                " color:#f0f3f6; font-weight:700; padding:1px 4px; }"
                                "QLineEdit:hover { border-color:#303844; }"
                                "QLineEdit:focus { background:#07090c; border-color:#388bfd; }")
        self.name.editingFinished.connect(self._name_changed)
        top.addWidget(self.name, 1)
        self.arm = self._button("R", "#da3633", "Record this track", track.armed)
        self.mute = self._button("M", "#d29922", "Mute", track.mute)
        self.solo = self._button("S", "#1f6feb", "Solo (only soloed tracks play)", track.solo)
        for b in (self.arm, self.mute, self.solo):
            top.addWidget(b)
        self.fx_btn = QToolButton()
        self.fx_btn.setText("FX")
        self.fx_btn.setFixedSize(30, 22)
        self.fx_btn.setToolTip("Effects on this track: EQ, compressor, reverb and plugins")
        self.fx_btn.clicked.connect(lambda: self.effects_requested.emit(self.track))
        top.addWidget(self.fx_btn)
        col.addLayout(top)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(lambda pos: self.menu_requested.emit(self.track, self.mapToGlobal(pos)))

        bottom = QHBoxLayout()
        bottom.setSpacing(6)
        vl = QLabel("VOL")
        vl.setStyleSheet("color:#6e7681; font-size:9px; font-weight:700;")
        bottom.addWidget(vl)
        self.vol = QSlider(Qt.Horizontal)
        self.vol.setRange(-600, 120)        # tenths of a dB
        self.vol.setValue(int(round(track.volume_db * 10)))
        self.vol.setToolTip("Volume (double-click to reset to 0 dB)")
        self.vol.valueChanged.connect(self._vol_changed)
        self.vol.mouseDoubleClickEvent = lambda e: self.vol.setValue(0)
        bottom.addWidget(self.vol, 3)
        self.vol_label = QLabel()
        self.vol_label.setFixedWidth(54)
        self.vol_label.setStyleSheet("color:#c9d1d9; font-size:10px;"
                                     " font-family:'Cascadia Mono', Consolas, 'DejaVu Sans Mono', monospace;")
        bottom.addWidget(self.vol_label)
        pl = QLabel("PAN")
        pl.setStyleSheet("color:#6e7681; font-size:9px; font-weight:700;")
        bottom.addWidget(pl)
        self.pan = QSlider(Qt.Horizontal)
        self.pan.setRange(-100, 100)
        self.pan.setValue(int(round(track.pan * 100)))
        self.pan.setToolTip("Pan (double-click to centre)")
        self.pan.setStyleSheet("QSlider::sub-page:horizontal { background:transparent; }")
        self.pan.valueChanged.connect(self._pan_changed)
        self.pan.mouseDoubleClickEvent = lambda e: self.pan.setValue(0)
        bottom.addWidget(self.pan, 2)
        col.addLayout(bottom)
        outer.addLayout(col, 1)

        self.meter = Meter(self, width=8)
        outer.addWidget(self.meter)
        self._update_vol_label()
        self.set_color(color)
        self.refresh_fx()

    def refresh_fx(self):
        """Light the FX button when an effect is on."""
        from . import trackfx
        on = trackfx.is_active(self.track)
        names = trackfx.summary(self.track)
        self.fx_btn.setToolTip(f"Effects: {names}" if on else "Effects on this track: EQ, compressor, reverb and plugins")
        self.fx_btn.setStyleSheet("QToolButton { background:%s; color:%s; border:1px solid %s; border-radius:11px;"
                                  " font-weight:800; font-size:10px; padding:0; }"
                                  "QToolButton:hover { color:white; border-color:#4a5462; }"
                                  % (("#1f6feb", "white", "#388bfd") if on else ("#212833", "#8b949e", "#303844")))

    def set_color(self, color: str):
        c = QColor(color)
        lum = 0.299 * c.red() + 0.587 * c.green() + 0.114 * c.blue()
        self.setStyleSheet(f"#trackHeader {{ border-left:4px solid {color}; border-bottom:1px solid #0e1116;"
                           " border-right:1px solid #262c36; background:#151a21; }")
        self.inp.setStyleSheet(f"QLabel {{ background:{color}; color:{'#0e1116' if lum > 140 else '#ffffff'};"
                               " border-radius:4px; font-size:10px; font-weight:800; padding:1px 4px; }")

    def _button(self, text, color, tip, checked):
        b = QToolButton()
        b.setText(text)
        b.setCheckable(True)
        b.setChecked(checked)
        b.setToolTip(tip)
        b.setFixedSize(24, 22)
        b.setStyleSheet(f"QToolButton {{ background:#212833; color:#8b949e; border:1px solid #303844; border-radius:11px;"
                        " font-weight:800; font-size:10px; padding:0; }"
                        "QToolButton:hover { color:white; }"
                        f"QToolButton:checked {{ background:{color}; border-color:{color}; color:white; }}")
        b.toggled.connect(self._buttons_changed)
        return b

    def _name_changed(self):
        new = self.name.text().strip() or self.track.name
        if new != self.track.name:
            self.track.name = new
            self.changed.emit()

    def _buttons_changed(self):
        self.track.armed = self.arm.isChecked()
        self.track.mute = self.mute.isChecked()
        self.track.solo = self.solo.isChecked()
        self.changed.emit()

    def _vol_changed(self, v):
        self.track.volume_db = v / 10.0
        self._update_vol_label()
        self.changed.emit()

    def _pan_changed(self, v):
        self.track.pan = v / 100.0
        self.pan.setToolTip(f"Pan {'C' if v == 0 else (f'L{-v}' if v < 0 else f'R{v}')} (double-click to centre)")
        self.changed.emit()

    def _update_vol_label(self):
        db = self.track.volume_db
        self.vol_label.setText("-inf dB" if db <= -60 else f"{db:+.1f} dB")

    def refresh(self):
        """Sync controls from the track (after loading / undo)."""
        for w in (self.arm, self.mute, self.solo, self.vol, self.pan):
            w.blockSignals(True)
        self.name.setText(self.track.name)
        self.arm.setChecked(self.track.armed)
        self.mute.setChecked(self.track.mute)
        self.solo.setChecked(self.track.solo)
        self.vol.setValue(int(round(self.track.volume_db * 10)))
        self.pan.setValue(int(round(self.track.pan * 100)))
        for w in (self.arm, self.mute, self.solo, self.vol, self.pan):
            w.blockSignals(False)
        self._update_vol_label()
        self.inp.setText(f"{self.track.input_channel + 1}")
        self.refresh_fx()


class TimelineMouse:
    """Shared click/drag behaviour for lanes and ruler: click seeks, drag selects."""

    def _tm_init(self, view: ViewState, timeline):
        self.view = view
        self.timeline = timeline
        self._press_x = None

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._press_x = e.position().x()

    def mouseMoveEvent(self, e):
        if self._press_x is not None and abs(e.position().x() - self._press_x) > 3:
            a = self.view.sample_at(self._press_x)
            b = self.view.sample_at(e.position().x())
            self.timeline.set_selection(min(a, b), max(a, b))

    def mouseReleaseEvent(self, e):
        if self._press_x is not None and abs(e.position().x() - self._press_x) <= 3:
            if e.modifiers() & Qt.ShiftModifier:
                self.timeline.set_selection(0, 0)
            self.timeline.seek_requested(self.view.sample_at(e.position().x()))
        self._press_x = None

    def wheelEvent(self, e):
        self.timeline.wheel(e, e.position().x())


class TrackLane(TimelineMouse, QWidget):
    def __init__(self, track: Track, color: str, view: ViewState, timeline, parent=None):
        QWidget.__init__(self, parent)
        self._tm_init(view, timeline)
        self.track = track
        self.color = QColor(color)
        self.setFixedHeight(ROW_H)
        self.setMinimumWidth(200)
        self._cache: QPixmap | None = None
        self.setMouseTracking(False)

    def invalidate(self):
        self._cache = None
        self.update()

    def resizeEvent(self, e):
        self._cache = None

    def _peaks(self) -> Peaks | None:
        tl = self.timeline
        live = tl.live_peaks(self.track)
        if live is not None:
            return live
        if not self.track.file:
            return None
        return tl.peak_cache.get(tl.session.abspath(self.track.file))

    def _render(self) -> QPixmap:
        w, h = max(1, self.width()), self.height()
        pm = QPixmap(w, h)
        pm.fill(QColor("#11151b"))
        p = QPainter(pm)
        p.setRenderHint(QPainter.Antialiasing, False)
        p.fillRect(0, h - 1, w, 1, QColor("#0b0e12"))
        tl = self.timeline
        live, offset, length = tl.live_region(self.track)
        if live is None:
            offset, length = self.track.offset, self.track.length
        peaks = self._peaks()
        if peaks is not None and (length > 0 or live is not None):
            x_start = max(0, int(self.view.x_of(offset)))
            x_end = min(w, int(math.ceil(self.view.x_of(offset + length))) + 1) if live is None else w
            if x_end > x_start:
                first = self.view.sample_at(x_start) - offset
                res = peaks.columns(first, self.view.samples_per_px, x_end - x_start)
                if res is not None:
                    mn, mx, valid = res
                    audible = tl.session.audible(self.track)
                    col = QColor(self.color)
                    if not audible:
                        col = QColor("#5a5e66")
                    bg = QColor(col)
                    bg.setAlpha(38)
                    vis = np.nonzero(valid)[0]
                    if len(vis):
                        bx0 = x_start + vis[0]
                        bx1 = x_start + vis[-1] + 1
                        p.fillRect(bx0, 2, bx1 - bx0, h - 5, bg)
                        edge = QColor(col)
                        edge.setAlpha(150)
                        p.fillRect(bx0, 2, bx1 - bx0, 2, edge)
                        mid = (h - 2) / 2
                        amp = (h - 8) / 2
                        top = [QPointF(x_start + i, mid - max(mx[i], 0.004) * amp) for i in vis]
                        bot = [QPointF(x_start + i, mid - min(mn[i], -0.004) * amp) for i in vis[::-1]]
                        p.setPen(Qt.NoPen)
                        p.setBrush(col)
                        p.drawPolygon(QPolygonF(top + bot))
                        p.setPen(QColor("#e6edf3"))
                        p.setFont(QFont(p.font().family(), 8))
                        p.drawText(bx0 + 4, 13, self.track.name)
        p.end()
        return pm

    def paintEvent(self, e):
        if self._cache is None or self._cache.width() != self.width():
            self._cache = self._render()
        p = QPainter(self)
        p.drawPixmap(0, 0, self._cache)
        tl = self.timeline
        s = tl.session
        if s.sel_end > s.sel_start:
            x0, x1 = self.view.x_of(s.sel_start), self.view.x_of(s.sel_end)
            p.fillRect(QRectF(x0, 0, x1 - x0, self.height()), QColor(255, 255, 255, 28))
        x = self.view.x_of(tl.playhead())
        if -2 <= x <= self.width() + 2:
            p.fillRect(QRectF(x, 0, 1.5, self.height()), QColor("#ff5050" if tl.is_recording() else "#ffffff"))


class Ruler(TimelineMouse, QWidget):
    def __init__(self, view: ViewState, timeline, parent=None):
        QWidget.__init__(self, parent)
        self._tm_init(view, timeline)
        self.setFixedHeight(RULER_H)
        self.setToolTip("Click to move the playhead. Drag to select a part (a song) to loop or export.")

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(0, 0, w, h, QColor("#151a21"))
        p.fillRect(0, h - 1, w, 1, QColor("#262c36"))
        sr = self.view.samplerate
        spp = self.view.samples_per_px
        # choose a tick spacing of at least ~80 px
        steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800, 3600]
        step = next((s for s in steps if s * sr / spp >= 80), 3600)
        t0 = self.view.x0 / sr
        t = math.floor(t0 / step) * step
        p.setPen(QColor("#6e7681"))
        f = p.font()
        f.setPointSize(8)
        p.setFont(f)
        while True:
            x = self.view.x_of(t * sr)
            if x > w:
                break
            if x >= -50:
                p.drawLine(int(x), h - 10, int(x), h)
                label = fmt_time(t * sr, sr, ms=step < 1)
                p.drawText(int(x) + 3, h - 13, label)
            t += step
        s = self.timeline.session
        if s.sel_end > s.sel_start:
            x0, x1 = self.view.x_of(s.sel_start), self.view.x_of(s.sel_end)
            p.fillRect(QRectF(x0, 0, x1 - x0, h), QColor(79, 163, 224, 90))
        x = self.view.x_of(self.timeline.playhead())
        if -6 <= x <= w + 6:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#ff5050" if self.timeline.is_recording() else "#ffffff"))
            p.drawPolygon(QPolygonF([QPointF(x - 6, 0), QPointF(x + 6, 0), QPointF(x, 10)]))
            p.fillRect(QRectF(x, 0, 1.5, h), QColor("#ffffff"))
