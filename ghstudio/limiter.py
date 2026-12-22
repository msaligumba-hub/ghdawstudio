"""Master limiter: holds the peaks of the stereo mix under -1 dBFS.

It only turns down the moments that would go over, so quieter audio passes unchanged.
It can't repair a voice that was already distorted when it was recorded.
"""
from __future__ import annotations

import numpy as np

CEILING = 10 ** (-1.0 / 20)
CHUNK = 64              # samples per gain step (1.3 ms at 48 kHz)
RELEASE_S = 0.15


class Limiter:
    def __init__(self, samplerate: int):
        self.gain = 1.0
        self.rise = 1.0 - float(np.exp(-CHUNK / (RELEASE_S * samplerate)))

    def process(self, x: np.ndarray) -> None:
        """Limit a (frames, channels) block in place. Keeps its state between blocks."""
        n = len(x)
        if not n:
            return
        starts = np.arange(0, n, CHUNK)
        peaks = np.maximum.reduceat(np.abs(x).max(axis=1), starts)
        need = np.minimum(1.0, CEILING / np.maximum(peaks, 1e-9))
        if self.gain >= 1.0 and need.min() >= 1.0:
            return
        # One gain per chunk edge, no higher than either neighbour allows, so the ramp between
        # edges can never let a peak through.
        edges = np.empty(len(need) + 1)
        edges[0] = min(self.gain, need[0])
        for i in range(len(need)):
            allowed = min(need[i], need[i + 1]) if i + 1 < len(need) else need[i]
            g = edges[i] + (1.0 - edges[i]) * self.rise
            edges[i + 1] = min(g, allowed)
        at = np.append(starts, n)
        x *= np.interp(np.arange(n), at, edges)[:, None].astype(x.dtype)
        self.gain = 1.0 if edges[-1] > 0.9999 else float(edges[-1])
