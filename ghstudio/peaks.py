"""Waveform overview data (min/max per block of samples), kept small enough
for 2-hour, 24-track church services."""
from __future__ import annotations

import os
import threading

import numpy as np
import soundfile as sf

PEAK_BLOCK = 1024          # samples per peak entry
_SCALE = 127.0


class Peaks:
    """Growable min/max store. Values are int8 (-127..127)."""

    def __init__(self):
        self._lock = threading.Lock()
        self._mins = np.zeros(0, dtype=np.int8)
        self._maxs = np.zeros(0, dtype=np.int8)
        self._count = 0
        self._carry = np.zeros(0, dtype=np.float32)
        self.complete = False

    def __len__(self):
        return self._count

    def _ensure(self, n):
        if n > len(self._mins):
            cap = max(n, int(len(self._mins) * 1.5) + 4096)
            for name in ("_mins", "_maxs"):
                old = getattr(self, name)
                new = np.zeros(cap, dtype=np.int8)
                new[:len(old)] = old
                setattr(self, name, new)

    def add_samples(self, x: np.ndarray):
        """Append mono float samples (any length)."""
        if self._carry.size:
            x = np.concatenate([self._carry, x])
        n_full = len(x) // PEAK_BLOCK
        if n_full:
            blocks = x[: n_full * PEAK_BLOCK].reshape(n_full, PEAK_BLOCK)
            mn = np.clip(blocks.min(axis=1) * _SCALE, -127, 127).astype(np.int8)
            mx = np.clip(blocks.max(axis=1) * _SCALE, -127, 127).astype(np.int8)
            with self._lock:
                self._ensure(self._count + n_full)
                self._mins[self._count:self._count + n_full] = mn
                self._maxs[self._count:self._count + n_full] = mx
                self._count += n_full
        self._carry = np.array(x[n_full * PEAK_BLOCK:], dtype=np.float32)

    def finish(self):
        if self._carry.size:
            pad = np.zeros(PEAK_BLOCK - self._carry.size, dtype=np.float32)
            c = self._carry
            self._carry = np.zeros(0, dtype=np.float32)
            self.add_samples(np.concatenate([c, pad]))
        self.complete = True

    def arrays(self) -> tuple[np.ndarray, np.ndarray]:
        """Current (mins, maxs) as int8 views (safe to read; they only grow)."""
        with self._lock:
            return self._mins[: self._count], self._maxs[: self._count]

    def columns(self, first_sample: float, samples_per_px: float, width: int):
        """Per-pixel (min, max, valid) for a lane `width` pixels wide whose
        left edge is at `first_sample` (relative to the start of the audio)."""
        mins, maxs = self.arrays()
        n = len(mins)
        if n == 0 or width <= 0:
            return None
        pos = first_sample + np.arange(width + 1) * samples_per_px
        blk = np.floor(pos / PEAK_BLOCK).astype(np.int64)
        valid = (blk[:-1] < n) & (blk[1:] >= 0) & (pos[1:] > 0)
        e0 = np.clip(blk[:-1], 0, n - 1)
        out_min = np.minimum.reduceat(mins, e0).astype(np.float32) / _SCALE
        out_max = np.maximum.reduceat(maxs, e0).astype(np.float32) / _SCALE
        # reduceat over [e0[i], e0[i+1]) can be one block too wide at the very end; fine for drawing
        return out_min, out_max, valid

    def view(self, start_block: int, end_block: int, columns: int) -> tuple[np.ndarray, np.ndarray]:
        """Min/max (as floats -1..1) for `columns` pixel columns covering the block range."""
        with self._lock:
            mins = self._mins[: self._count]
            maxs = self._maxs[: self._count]
            start_block = max(0, start_block)
            end_block = min(self._count, end_block)
            if end_block <= start_block or columns <= 0:
                return np.zeros(0), np.zeros(0)
            seg_min = mins[start_block:end_block].astype(np.float32)
            seg_max = maxs[start_block:end_block].astype(np.float32)
        n = len(seg_min)
        if n > columns:
            edges = np.linspace(0, n, columns + 1).astype(int)
            edges[-1] = n
            idx = edges[:-1]
            out_min = np.minimum.reduceat(seg_min, idx)
            out_max = np.maximum.reduceat(seg_max, idx)
        else:
            out_min, out_max = seg_min, seg_max
        return out_min / _SCALE, out_max / _SCALE

    # ---------- cache on disk ----------
    def save(self, path: str):
        with self._lock:
            np.savez_compressed(path, mins=self._mins[: self._count], maxs=self._maxs[: self._count])

    @classmethod
    def load(cls, path: str) -> "Peaks":
        d = np.load(path)
        p = cls()
        p._mins = d["mins"].astype(np.int8)
        p._maxs = d["maxs"].astype(np.int8)
        p._count = len(p._mins)
        p.complete = True
        return p


def peaks_path(wav_path: str) -> str:
    return os.path.splitext(wav_path)[0] + ".peaks.npz"


def build_peaks(wav_path: str, peaks: Peaks | None = None, stop: threading.Event | None = None) -> Peaks:
    """Read a WAV file in blocks and fill a Peaks (uses the cache if it's newer)."""
    cache = peaks_path(wav_path)
    try:
        if os.path.exists(cache) and os.path.getmtime(cache) >= os.path.getmtime(wav_path):
            return Peaks.load(cache)
    except Exception:
        pass
    p = peaks or Peaks()
    with sf.SoundFile(wav_path) as f:
        for block in f.blocks(blocksize=PEAK_BLOCK * 256, dtype="float32", always_2d=True):
            if stop is not None and stop.is_set():
                return p
            p.add_samples(block[:, 0])
    p.finish()
    try:
        p.save(cache)
    except Exception:
        pass
    return p
