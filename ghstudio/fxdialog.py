"""The Effects window for one recorded track: EQ, compressor, reverb and VST3 plugins.

These change playback (including virtual soundcheck) and export only. The live sound in
the room is the mixer's job, and the recorded WAV files are never changed.
"""
from __future__ import annotations

import math
import os

from PySide6.QtCore import Qt, Signal, QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QPainterPath, QFont, QBrush, QLinearGradient
from PySide6.QtWidgets import (QDialog, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
                               QPushButton, QCheckBox, QComboBox, QFrame, QFileDialog, QMessageBox,
                               QSizePolicy, QToolButton, QApplication)

from . import theme
from . import trackfx


# ---------------------------------------------------------------- a knob
class Knob(QWidget):
    """A round knob: drag up/down (Shift for fine), mouse wheel, double-click for its default."""
    valueChanged = Signal(float)

    def __init__(self, label, lo, hi, default, value=None, log=False, fmt=None, color=theme.ACCENT_HI, parent=None):
        super().__init__(parent)
        self.label, self.lo, self.hi, self.default, self.log = label, lo, hi, default, log
        self.fmt = fmt or (lambda v: f"{v:.1f}")
        self.color = QColor(color)
        self._v = default if value is None else value
        self._drag = None
        self.setFixedSize(70, 86)
        self.setCursor(Qt.SizeVerCursor)
        self.setFocusPolicy(Qt.WheelFocus)
        self._tip()

    def _tip(self):
        self.setToolTip(f"{self.label}: {self.fmt(self._v)}\nDrag up or down (hold Shift for fine), "
                        "or use the mouse wheel. Double-click to reset.")

    def value(self):
        return self._v

    def _norm(self, v):
        if self.log:
            return (math.log(v) - math.log(self.lo)) / (math.log(self.hi) - math.log(self.lo))
        return (v - self.lo) / (self.hi - self.lo)

    def _from_norm(self, n):
        n = max(0.0, min(1.0, n))
        if self.log:
            return math.exp(math.log(self.lo) + n * (math.log(self.hi) - math.log(self.lo)))
        return self.lo + n * (self.hi - self.lo)

    def setValue(self, v, emit=True):
        v = max(self.lo, min(self.hi, float(v)))
        if abs(v - self._v) < 1e-9:
            return
        self._v = v
        self._tip()
        self.update()
        if emit:
            self.valueChanged.emit(v)

    def set_color(self, c):
        self.color = QColor(c)
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self._drag = (e.position().y(), self._norm(self._v))

    def mouseMoveEvent(self, e):
        if self._drag is None:
            return
        y0, n0 = self._drag
        scale = 600.0 if e.modifiers() & Qt.ShiftModifier else 150.0
        self.setValue(self._from_norm(n0 + (y0 - e.position().y()) / scale))

    def mouseReleaseEvent(self, e):
        self._drag = None

    def mouseDoubleClickEvent(self, e):
        self.setValue(self.default)

    def wheelEvent(self, e):
        step = 0.01 if e.modifiers() & Qt.ShiftModifier else 0.04
        d = 1 if e.angleDelta().y() > 0 else -1
        self.setValue(self._from_norm(self._norm(self._v) + d * step))

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w = self.width()
        r = 21
        c = QPointF(w / 2, 31)
        rect = QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r)
        on = self.isEnabled()
        p.setPen(QPen(QColor("#262c36"), 4, Qt.SolidLine, Qt.RoundCap))
        p.drawArc(rect, 225 * 16, -270 * 16)
        n = self._norm(self._v)
        # bipolar knobs (gain) light from the middle
        start = 0.5 if (self.lo < 0 < self.hi and not self.log) else 0.0
        col = self.color if on else QColor("#3d444d")
        p.setPen(QPen(col, 4, Qt.SolidLine, Qt.RoundCap))
        a0 = 225 - 270 * start
        p.drawArc(rect, int(a0 * 16), int(-270 * (n - start) * 16))
        inner = QRectF(c.x() - 15, c.y() - 15, 30, 30)
        g = QLinearGradient(inner.topLeft(), inner.bottomLeft())
        g.setColorAt(0, QColor("#353d49"))
        g.setColorAt(1, QColor("#1c2129"))
        p.setPen(QPen(QColor("#0b0e12"), 1))
        p.setBrush(QBrush(g))
        p.drawEllipse(inner)
        ang = math.radians(225 - 270 * n)
        p.setPen(QPen(QColor("#e6edf3") if on else QColor("#59616b"), 2.2, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(QPointF(c.x() + 6 * math.cos(ang), c.y() - 6 * math.sin(ang)),
                   QPointF(c.x() + 13 * math.cos(ang), c.y() - 13 * math.sin(ang)))
        f = QFont(self.font())
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(theme.TEXT_2 if on else "#59616b"))
        p.drawText(QRectF(0, 54, w, 14), Qt.AlignCenter, self.fmt(self._v))
        f.setBold(False)
        f.setPointSizeF(7.5)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED if on else "#3d444d"))
        p.drawText(QRectF(0, 69, w, 14), Qt.AlignCenter, self.label.upper())
        p.end()


# ---------------------------------------------------------------- EQ curve
def _biquad_mag(kind, f0, gain_db, q, sr, freqs):
    """Magnitude in dB of an RBJ cookbook filter at each frequency."""
    A = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * f0 / sr
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / (2 * q)
    if kind == "hp":
        b = [(1 + cw) / 2, -(1 + cw), (1 + cw) / 2]
        a = [1 + alpha, -2 * cw, 1 - alpha]
    elif kind == "peak":
        b = [1 + alpha * A, -2 * cw, 1 - alpha * A]
        a = [1 + alpha / A, -2 * cw, 1 - alpha / A]
    elif kind == "low":
        s = 2 * math.sqrt(A) * alpha
        b = [A * ((A + 1) - (A - 1) * cw + s), 2 * A * ((A - 1) - (A + 1) * cw), A * ((A + 1) - (A - 1) * cw - s)]
        a = [(A + 1) + (A - 1) * cw + s, -2 * ((A - 1) + (A + 1) * cw), (A + 1) + (A - 1) * cw - s]
    else:  # high shelf
        s = 2 * math.sqrt(A) * alpha
        b = [A * ((A + 1) + (A - 1) * cw + s), -2 * A * ((A - 1) + (A + 1) * cw), A * ((A + 1) + (A - 1) * cw - s)]
        a = [(A + 1) - (A - 1) * cw + s, 2 * ((A - 1) - (A + 1) * cw), (A + 1) - (A - 1) * cw - s]
    out = []
    for f in freqs:
        w = 2 * math.pi * f / sr
        z1 = complex(math.cos(-w), math.sin(-w))
        z2 = z1 * z1
        h = (b[0] + b[1] * z1 + b[2] * z2) / (a[0] + a[1] * z1 + a[2] * z2)
        out.append(20 * math.log10(max(abs(h), 1e-9)))
    return out


def eq_response(eq: dict, sr=48000, n=160):
    freqs = [20 * (1000 ** (i / (n - 1))) for i in range(n)]     # 20 Hz .. 20 kHz
    total = [0.0] * n
    if not eq.get("on"):
        return freqs, total
    parts = [("low", eq["low_freq"], eq["low_gain"], 0.707), ("peak", eq["mid_freq"], eq["mid_gain"], eq["mid_q"]),
             ("high", eq["high_freq"], eq["high_gain"], 0.707)]
    if eq.get("hpf_on"):
        parts.insert(0, ("hp", eq["hpf"], 0.0, 0.707))
    for kind, f0, g, q in parts:
        for i, m in enumerate(_biquad_mag(kind, f0, g, q, sr, freqs)):
            total[i] += m
    return freqs, total


class EqCurve(QWidget):
    def __init__(self, color, parent=None):
        super().__init__(parent)
        self.color = QColor(color)
        self.eq = dict(trackfx.DEFAULTS["eq"])
        self.setMinimumHeight(150)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_eq(self, eq):
        self.eq = dict(eq)
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(QPen(QColor("#20262f"), 1))
        p.setBrush(QColor(theme.INSET))
        p.drawRoundedRect(r, 7, 7)
        left, right, top, bot = r.left() + 34, r.right() - 8, r.top() + 8, r.bottom() - 18
        rng = 18.0

        def x_of(f):
            return left + (math.log10(f) - math.log10(20)) / 3.0 * (right - left)

        def y_of(db):
            db = max(-rng, min(rng, db))
            return top + (rng - db) / (2 * rng) * (bot - top)

        f = QFont(self.font())
        f.setPointSizeF(7.5)
        p.setFont(f)
        for db in (-12, -6, 0, 6, 12):
            y = y_of(db)
            p.setPen(QPen(QColor("#2a313b" if db else "#3a4350"), 1))
            p.drawLine(QPointF(left, y), QPointF(right, y))
            p.setPen(QColor(theme.FAINT))
            p.drawText(QRectF(r.left(), y - 7, 30, 14), Qt.AlignRight | Qt.AlignVCenter, f"{db:+d}" if db else "0")
        for fr, lab in ((50, "50"), (100, "100"), (200, "200"), (500, "500"), (1000, "1k"), (2000, "2k"),
                        (5000, "5k"), (10000, "10k")):
            x = x_of(fr)
            p.setPen(QPen(QColor("#20262f"), 1))
            p.drawLine(QPointF(x, top), QPointF(x, bot))
            p.setPen(QColor(theme.FAINT))
            p.drawText(QRectF(x - 20, bot + 2, 40, 14), Qt.AlignCenter, lab)
        freqs, mags = eq_response(self.eq)
        path = QPainterPath()
        for i, (fr, m) in enumerate(zip(freqs, mags)):
            pt = QPointF(x_of(fr), y_of(m))
            path.moveTo(pt) if i == 0 else path.lineTo(pt)
        on = self.eq.get("on")
        col = QColor(self.color if on else QColor("#59616b"))
        fill = QPainterPath(path)
        fill.lineTo(QPointF(right, y_of(0)))
        fill.lineTo(QPointF(left, y_of(0)))
        fill.closeSubpath()
        fc = QColor(col)
        fc.setAlpha(45 if on else 15)
        p.fillPath(fill, fc)
        p.setPen(QPen(col, 2.2))
        p.setBrush(Qt.NoBrush)
        p.drawPath(path)
        if on:
            pts = [(self.eq["low_freq"], self.eq["low_gain"]), (self.eq["mid_freq"], self.eq["mid_gain"]),
                   (self.eq["high_freq"], self.eq["high_gain"])]
            if self.eq.get("hpf_on"):
                pts.insert(0, (self.eq["hpf"], 0.0))
            for fr, g in pts:
                p.setPen(QPen(QColor("#0e1116"), 1.5))
                p.setBrush(col)
                p.drawEllipse(QPointF(x_of(fr), y_of(g)), 4.5, 4.5)
        p.end()


# ---------------------------------------------------------------- helpers
def _hz(v):
    return f"{v / 1000:.1f}k" if v >= 1000 else f"{v:.0f}"


def _db(v):
    return f"{v:+.1f} dB"


def _toggle(text):
    b = QPushButton(text)
    b.setCheckable(True)
    b.setMinimumHeight(28)
    b.setStyleSheet(f"QPushButton {{ background:#212833; border:1px solid {theme.BORDER_2}; border-radius:14px;"
                    f" color:{theme.MUTED}; font-weight:800; font-size:11px; padding:3px 14px; }}"
                    "QPushButton:hover { color:white; }"
                    f"QPushButton:checked {{ background:{theme.ACCENT}; border-color:{theme.ACCENT_HI}; color:white; }}")
    return b


def _card():
    f = QFrame()
    f.setObjectName("card")
    return f


class EffectsDialog(QDialog):
    """Effects for one track. Every change is saved and heard straight away during playback
    (after a moment, because playback reads a little ahead)."""
    changed = Signal(object)     # track

    def __init__(self, track, color, samplerate=48000, parent=None):
        super().__init__(parent)
        self.track = track
        self.color = color
        self.sr = samplerate
        self.fx = trackfx.settings(track)
        self.setWindowTitle(f"Effects · {track.name}")
        self.setMinimumWidth(760)
        self._loading = True
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        head = QHBoxLayout()
        badge = QLabel(f"{track.input_channel + 1}")
        badge.setStyleSheet(f"QLabel {{ background:{color}; color:{theme.readable_on(color)}; border-radius:5px;"
                            " font-size:12px; font-weight:800; padding:2px 7px; }")
        head.addWidget(badge)
        self.title = QLabel(track.name)
        self.title.setStyleSheet(f"font-size:17px; font-weight:700; color:{theme.TEXT};")
        head.addWidget(self.title)
        head.addStretch(1)
        note = QLabel("Changes playback and export only, not the live sound in the room")
        note.setObjectName("hint")
        head.addWidget(note)
        lay.addLayout(head)

        if not trackfx.AVAILABLE:
            warn = QLabel("Effects aren't available on this computer because the audio effects library "
                          f"didn't load.\n{trackfx.IMPORT_ERROR}")
            warn.setWordWrap(True)
            warn.setStyleSheet(f"color:{theme.WARN};")
            lay.addWidget(warn)

        # ---- EQ
        eqc = _card()
        el = QVBoxLayout(eqc)
        el.setContentsMargins(14, 10, 14, 12)
        el.setSpacing(8)
        row = QHBoxLayout()
        row.addWidget(self._section("EQ"))
        row.addStretch(1)
        reset = QPushButton("Flat")
        reset.setToolTip("Set every EQ band back to 0 dB")
        reset.clicked.connect(self._eq_flat)
        row.addWidget(reset)
        self.eq_on = _toggle("ON")
        row.addWidget(self.eq_on)
        el.addLayout(row)
        self.curve = EqCurve(color)
        el.addWidget(self.curve, 1)
        knobs = QHBoxLayout()
        knobs.setSpacing(2)
        e = self.fx["eq"]
        self.hpf_on = _toggle("HPF")
        self.hpf_on.setToolTip("High-pass filter: cuts rumble and handling noise below its frequency")
        hp = QVBoxLayout()
        hp.addStretch(1)
        hp.addWidget(self.hpf_on)
        hp.addStretch(1)
        knobs.addLayout(hp)
        self.k_hpf = Knob("HPF", 20, 400, 80, e["hpf"], log=True, fmt=_hz, color=color)
        self.k_low_g = Knob("Low", -15, 15, 0, e["low_gain"], fmt=_db, color=color)
        self.k_low_f = Knob("Low freq", 40, 600, 120, e["low_freq"], log=True, fmt=_hz, color=color)
        self.k_mid_g = Knob("Mid", -15, 15, 0, e["mid_gain"], fmt=_db, color=color)
        self.k_mid_f = Knob("Mid freq", 150, 8000, 1000, e["mid_freq"], log=True, fmt=_hz, color=color)
        self.k_mid_q = Knob("Mid width", 0.3, 6.0, 1.0, e["mid_q"], log=True, fmt=lambda v: f"Q {v:.1f}", color=color)
        self.k_high_g = Knob("High", -15, 15, 0, e["high_gain"], fmt=_db, color=color)
        self.k_high_f = Knob("High freq", 1500, 16000, 8000, e["high_freq"], log=True, fmt=_hz, color=color)
        self.eq_knobs = [self.k_hpf, self.k_low_g, self.k_low_f, self.k_mid_g, self.k_mid_f, self.k_mid_q,
                         self.k_high_g, self.k_high_f]
        for i, k in enumerate(self.eq_knobs):
            if i in (1, 3, 6):
                sep = QFrame()
                sep.setFixedSize(1, 56)
                sep.setStyleSheet(f"background:{theme.BORDER};")
                knobs.addSpacing(6)
                knobs.addWidget(sep)
                knobs.addSpacing(6)
            knobs.addWidget(k)
            k.valueChanged.connect(self._eq_changed)
        knobs.addStretch(1)
        el.addLayout(knobs)
        lay.addWidget(eqc, 1)
        self.eq_on.setChecked(e["on"])
        self.hpf_on.setChecked(e["hpf_on"])
        self.eq_on.toggled.connect(self._eq_changed)
        self.hpf_on.toggled.connect(self._eq_changed)

        # ---- compressor and reverb
        two = QHBoxLayout()
        two.setSpacing(10)
        c = self.fx["comp"]
        cc = _card()
        cl = QVBoxLayout(cc)
        cl.setContentsMargins(14, 10, 14, 12)
        row = QHBoxLayout()
        row.addWidget(self._section("Compressor"))
        row.addStretch(1)
        self.comp_on = _toggle("ON")
        self.comp_on.setChecked(c["on"])
        row.addWidget(self.comp_on)
        cl.addLayout(row)
        kr = QHBoxLayout()
        kr.setSpacing(0)
        self.k_thr = Knob("Threshold", -50, 0, -18, c["threshold"], fmt=lambda v: f"{v:.0f} dB", color=color)
        self.k_ratio = Knob("Ratio", 1, 20, 3, c["ratio"], log=True, fmt=lambda v: f"{v:.1f}:1", color=color)
        self.k_att = Knob("Attack", 0.5, 100, 10, c["attack"], log=True, fmt=lambda v: f"{v:.0f} ms" if v >= 10 else f"{v:.1f} ms", color=color)
        self.k_rel = Knob("Release", 20, 1000, 120, c["release"], log=True, fmt=lambda v: f"{v:.0f} ms", color=color)
        self.k_make = Knob("Make-up", 0, 18, 0, c["makeup"], fmt=_db, color=color)
        self.comp_knobs = [self.k_thr, self.k_ratio, self.k_att, self.k_rel, self.k_make]
        for k in self.comp_knobs:
            kr.addWidget(k)
            k.valueChanged.connect(self._comp_changed)
        kr.addStretch(1)
        cl.addLayout(kr)
        self.comp_on.toggled.connect(self._comp_changed)
        two.addWidget(cc, 5)

        r = self.fx["reverb"]
        rc = _card()
        rl = QVBoxLayout(rc)
        rl.setContentsMargins(14, 10, 14, 12)
        row = QHBoxLayout()
        row.addWidget(self._section("Reverb"))
        row.addStretch(1)
        self.rev_on = _toggle("ON")
        self.rev_on.setChecked(r["on"])
        row.addWidget(self.rev_on)
        rl.addLayout(row)
        kr = QHBoxLayout()
        kr.setSpacing(0)
        pct = lambda v: f"{v * 100:.0f}%"
        self.k_size = Knob("Size", 0, 1, 0.5, r["size"], fmt=pct, color=color)
        self.k_damp = Knob("Damping", 0, 1, 0.5, r["damping"], fmt=pct, color=color)
        self.k_mix = Knob("Amount", 0, 1, 0.25, r["mix"], fmt=pct, color=color)
        self.rev_knobs = [self.k_size, self.k_damp, self.k_mix]
        for k in self.rev_knobs:
            kr.addWidget(k)
            k.valueChanged.connect(self._rev_changed)
        kr.addStretch(1)
        rl.addLayout(kr)
        self.rev_on.toggled.connect(self._rev_changed)
        two.addWidget(rc, 3)
        lay.addLayout(two)

        # ---- plugins
        pc = _card()
        pl = QVBoxLayout(pc)
        pl.setContentsMargins(14, 10, 14, 12)
        pl.setSpacing(6)
        row = QHBoxLayout()
        row.addWidget(self._section("Plugins (VST3)"))
        row.addStretch(1)
        pl.addLayout(row)
        self.plug_rows = QVBoxLayout()
        self.plug_rows.setSpacing(4)
        pl.addLayout(self.plug_rows)
        add = QHBoxLayout()
        self.plug_pick = QComboBox()
        self.plug_pick.setMinimumWidth(300)
        add.addWidget(self.plug_pick, 1)
        self.add_btn = QPushButton("Add")
        self.add_btn.clicked.connect(self._add_installed)
        add.addWidget(self.add_btn)
        self.browse_btn = QPushButton("Browse…")
        self.browse_btn.setToolTip("Pick a .vst3 plugin that isn't in the usual VST3 folder")
        self.browse_btn.clicked.connect(self._browse)
        add.addWidget(self.browse_btn)
        pl.addLayout(add)
        self.plug_hint = QLabel("Plugins in C:\\Program Files\\Common Files\\VST3 are listed. They run after the "
                                "EQ and compressor, before the reverb. A plugin's own window opens with Edit; "
                                "GH Studio waits until you close it.")
        self.plug_hint.setObjectName("hint")
        self.plug_hint.setWordWrap(True)
        pl.addWidget(self.plug_hint)
        lay.addWidget(pc)

        bottom = QHBoxLayout()
        bottom.addStretch(1)
        close = QPushButton("Close")
        close.setDefault(True)
        close.clicked.connect(self.close)
        bottom.addWidget(close)
        lay.addLayout(bottom)

        self._fill_installed()
        self._rebuild_plugins()
        self._sync_enabled()
        self.curve.set_eq(self.fx["eq"])
        self._loading = False

    # ---- small builders
    @staticmethod
    def _section(text):
        l = QLabel(text.upper())
        l.setObjectName("section")
        return l

    def _fill_installed(self):
        self.plug_pick.clear()
        found = trackfx.installed_vst3()
        if not trackfx.AVAILABLE:
            self.plug_pick.addItem("Plugins aren't available on this computer")
        elif not found:
            self.plug_pick.addItem("No VST3 plugins found in the usual folder")
        for path in found:
            self.plug_pick.addItem(os.path.splitext(os.path.basename(path.rstrip("\\/")))[0], path)
        self.add_btn.setEnabled(bool(found))
        self.browse_btn.setEnabled(trackfx.AVAILABLE)

    def _rebuild_plugins(self):
        while self.plug_rows.count():
            it = self.plug_rows.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        for i, p in enumerate(self.fx["plugins"]):
            w = QFrame()
            w.setStyleSheet(f"QFrame {{ background:#1a1f27; border:1px solid {theme.BORDER}; border-radius:6px; }}"
                            " QLabel, QCheckBox { border:0; background:transparent; }")
            h = QHBoxLayout(w)
            h.setContentsMargins(8, 4, 6, 4)
            on = QCheckBox()
            on.setChecked(p["on"])
            on.setToolTip("Switch this plugin on or off")
            on.toggled.connect(lambda v, i=i: self._plug_on(i, v))
            h.addWidget(on)
            name = QLabel(f"{i + 1}.  {p['name']}")
            name.setStyleSheet(f"color:{theme.TEXT}; font-weight:600;")
            name.setToolTip(p["path"])
            h.addWidget(name, 1)
            ed = QPushButton("Edit")
            ed.setToolTip("Open the plugin's own window. GH Studio waits until you close it.")
            ed.clicked.connect(lambda _=False, i=i: self._plug_edit(i))
            h.addWidget(ed)
            for txt, d, tip in (("▲", -1, "Move up"), ("▼", 1, "Move down")):
                b = QToolButton()
                b.setText(txt)
                b.setToolTip(tip)
                b.setEnabled(0 <= i + d < len(self.fx["plugins"]))
                b.clicked.connect(lambda _=False, i=i, d=d: self._plug_move(i, d))
                h.addWidget(b)
            rm = QToolButton()
            rm.setText("✕")
            rm.setToolTip("Remove this plugin")
            rm.clicked.connect(lambda _=False, i=i: self._plug_remove(i))
            h.addWidget(rm)
            self.plug_rows.addWidget(w)

    def _sync_enabled(self):
        ok = trackfx.AVAILABLE
        e = self.eq_on.isChecked() and ok
        for k in self.eq_knobs:
            k.setEnabled(e)
        self.k_hpf.setEnabled(e and self.hpf_on.isChecked())
        self.hpf_on.setEnabled(e)
        for k in self.comp_knobs:
            k.setEnabled(self.comp_on.isChecked() and ok)
        for k in self.rev_knobs:
            k.setEnabled(self.rev_on.isChecked() and ok)
        for b in (self.eq_on, self.comp_on, self.rev_on):
            b.setEnabled(ok)

    # ---- changes
    def _commit(self):
        if self._loading:
            return
        self.track.fx = self.fx
        self.fx = trackfx.settings(self.track)
        self.track.fx = self.fx
        trackfx.changed(self.track)
        self._sync_enabled()
        self.changed.emit(self.track)

    def _eq_changed(self, *_):
        e = self.fx["eq"]
        e.update(on=self.eq_on.isChecked(), hpf_on=self.hpf_on.isChecked(), hpf=self.k_hpf.value(),
                 low_gain=self.k_low_g.value(), low_freq=self.k_low_f.value(), mid_gain=self.k_mid_g.value(),
                 mid_freq=self.k_mid_f.value(), mid_q=self.k_mid_q.value(), high_gain=self.k_high_g.value(),
                 high_freq=self.k_high_f.value())
        self.curve.set_eq(e)
        self._commit()

    def _eq_flat(self):
        self._loading = True
        for k in (self.k_low_g, self.k_mid_g, self.k_high_g):
            k.setValue(0)
        self._loading = False
        self._eq_changed()

    def _comp_changed(self, *_):
        self.fx["comp"].update(on=self.comp_on.isChecked(), threshold=self.k_thr.value(), ratio=self.k_ratio.value(),
                               attack=self.k_att.value(), release=self.k_rel.value(), makeup=self.k_make.value())
        self._commit()

    def _rev_changed(self, *_):
        self.fx["reverb"].update(on=self.rev_on.isChecked(), size=self.k_size.value(), damping=self.k_damp.value(),
                                 mix=self.k_mix.value())
        self._commit()

    # ---- plugins
    def _add_plugin(self, path):
        QApplication.setOverrideCursor(Qt.WaitCursor)
        try:
            plug = trackfx.load_vst3(path)
            name = trackfx.plugin_name(plug, os.path.basename(path))
            state = trackfx.plugin_state(plug)
        except Exception as exc:
            QApplication.restoreOverrideCursor()
            QMessageBox.warning(self, "Plugin", f"Couldn't load this plugin:\n{path}\n\n{exc}")
            return
        QApplication.restoreOverrideCursor()
        self.fx["plugins"].append({"path": path, "name": name, "on": True, "state": state})
        self._commit()
        self._rebuild_plugins()

    def _add_installed(self):
        path = self.plug_pick.currentData()
        if path:
            self._add_plugin(path)

    def _browse(self):
        start = r"C:\Program Files\Common Files\VST3" if os.path.isdir(r"C:\Program Files\Common Files\VST3") else ""
        path, _ = QFileDialog.getOpenFileName(self, "Choose a VST3 plugin", start, "VST3 plugin (*.vst3)")
        if not path:
            return
        # a file picked inside a plugin bundle: use the bundle folder
        norm = path.replace("\\", "/")
        if "/Contents/" in norm:
            path = path[:norm.index("/Contents/")]
        self._add_plugin(path)

    def _plug_on(self, i, on):
        self.fx["plugins"][i]["on"] = on
        self._commit()

    def _plug_move(self, i, d):
        pl = self.fx["plugins"]
        j = i + d
        if 0 <= j < len(pl):
            pl[i], pl[j] = pl[j], pl[i]
            self._commit()
            self._rebuild_plugins()

    def _plug_remove(self, i):
        del self.fx["plugins"][i]
        self._commit()
        self._rebuild_plugins()

    def _plug_edit(self, i):
        p = self.fx["plugins"][i]
        try:
            plug = trackfx.load_vst3(p["path"], p["state"])
        except Exception as exc:
            QMessageBox.warning(self, "Plugin", f"Couldn't open {p['name']}:\n{exc}")
            return
        try:
            plug.show_editor()          # waits until the plugin's window is closed
        except Exception as exc:
            QMessageBox.warning(self, "Plugin", f"{p['name']} has no window that can be opened here.\n{exc}")
            return
        p["state"] = trackfx.plugin_state(plug)
        self._commit()
