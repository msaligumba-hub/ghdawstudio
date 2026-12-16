"""Editing recorded tracks without touching the WAV files.

A track's current take is one WAV file. Its edits are a list of clips over that file,
saved in Track.edits:

    {"start": timeline position, "src": position in the file, "len": samples,
     "gain_db": volume change, "fade_in": samples, "fade_out": samples}

No edits (an empty list) means one clip: the whole file at Track.offset. Cutting splits
and removes clips, volume changes set a clip's gain, and fades shape a clip's ends.
Playback and export read the clips through render(). Each clip edge gets a very short
fade so cuts don't click.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, asdict

import numpy as np

DECLICK = 96            # samples (2 ms at 48 kHz) faded at every clip edge
MIN_LEN = 32            # clips shorter than this are dropped


@dataclass
class Clip:
    start: int
    src: int
    len: int
    gain_db: float = 0.0
    fade_in: int = 0
    fade_out: int = 0

    @property
    def end(self) -> int:
        return self.start + self.len


def clips(track) -> list[Clip]:
    """The track's clips, in timeline order."""
    if not getattr(track, "file", "") or track.length <= 0:
        return []
    ed = getattr(track, "edits", None)
    if not ed:
        return [Clip(track.offset, 0, track.length)]
    out = []
    for d in ed:
        try:
            c = Clip(int(d["start"]), int(d["src"]), int(d["len"]), float(d.get("gain_db", 0.0)),
                     int(d.get("fade_in", 0)), int(d.get("fade_out", 0)))
        except (KeyError, TypeError, ValueError):
            continue
        # keep inside the file
        if c.src < 0:
            c.start, c.len, c.src = c.start - c.src, c.len + c.src, 0
        c.len = min(c.len, track.length - c.src)
        if c.len >= MIN_LEN:
            c.fade_in = max(0, min(c.fade_in, c.len))
            c.fade_out = max(0, min(c.fade_out, c.len))
            out.append(c)
    out.sort(key=lambda c: c.start)
    return out


def set_clips(track, cl: list[Clip]) -> None:
    cl = sorted((c for c in cl if c.len >= MIN_LEN), key=lambda c: c.start)
    if len(cl) == 1 and cl[0] == Clip(track.offset, 0, track.length):
        track.edits = []
    else:
        track.edits = [asdict(c) for c in cl]


def is_edited(track) -> bool:
    return bool(getattr(track, "edits", None))


def track_end(track) -> int:
    cl = clips(track)
    return max((c.end for c in cl), default=0)


# ---------------------------------------------------------------- operations
def _split_list(cl: list[Clip], at: int) -> list[Clip]:
    out = []
    for c in cl:
        if c.start < at < c.end:
            k = at - c.start
            a = Clip(c.start, c.src, k, c.gain_db, min(c.fade_in, k), 0)
            b = Clip(at, c.src + k, c.len - k, c.gain_db, 0, min(c.fade_out, c.len - k))
            out += [a, b]
        else:
            out.append(c)
    return out


def split(track, at: int) -> bool:
    cl = clips(track)
    new = _split_list(cl, int(at))
    if len(new) == len(cl):
        return False
    set_clips(track, new)
    return True


def delete_range(track, a: int, b: int) -> bool:
    """Remove the audio between a and b, leaving silence (nothing else moves)."""
    cl = clips(track)
    if not cl or b <= a:
        return False
    cl = _split_list(_split_list(cl, a), b)
    new = [c for c in cl if not (c.start >= a and c.end <= b)]
    if len(new) == len(cl):
        return False
    set_clips(track, new)
    return True


def keep_range(track, a: int, b: int) -> bool:
    """Remove everything outside a..b."""
    cl = clips(track)
    if not cl or b <= a:
        return False
    cl = _split_list(_split_list(cl, a), b)
    new = [c for c in cl if c.start >= a and c.end <= b]
    if [asdict(c) for c in new] == [asdict(c) for c in cl]:
        return False
    set_clips(track, new)
    return True


def change_gain(track, db: float, a: int | None = None, b: int | None = None) -> bool:
    """Turn the audio up or down by db: all of it, or only between a and b."""
    cl = clips(track)
    if not cl:
        return False
    if a is not None and b is not None and b > a:
        cl = _split_list(_split_list(cl, a), b)
        targets = [c for c in cl if c.start >= a and c.end <= b]
    else:
        targets = cl
    if not targets:
        return False
    for c in targets:
        c.gain_db = max(-60.0, min(36.0, round(c.gain_db + db, 2)))
    set_clips(track, cl)
    return True


def fade(track, a: int, b: int, kind: str) -> bool:
    """Fade in ("in": silent at a, full at b) or out ("out": full at a, silent at b).
    The recording is split at a (fade in) or b (fade out) so the fade starts or ends there;
    audio outside the selection is left as it is."""
    cl = clips(track)
    if not cl or b <= a:
        return False
    if kind == "in":
        cl = _split_list(cl, a)
        for c in cl:
            if c.end > a and c.start < b:
                if c.start < a:
                    continue
                c.fade_in = min(c.len, b - c.start)
                set_clips(track, cl)
                return True
    else:
        cl = _split_list(cl, b)
        for c in reversed(cl):
            if c.end > a and c.start < b:
                if c.end > b:
                    continue
                c.fade_out = min(c.len, c.end - a)
                set_clips(track, cl)
                return True
    return False


def reset(track) -> bool:
    if not is_edited(track):
        return False
    track.edits = []
    return True


# ---------------------------------------------------------------- undo
def snapshot(tracks) -> list:
    return [(t, copy.deepcopy(getattr(t, "edits", []))) for t in tracks]


def restore(snap) -> None:
    for t, ed in snap:
        t.edits = copy.deepcopy(ed)


# ---------------------------------------------------------------- reading
def _ramp(n: int, rising: bool) -> np.ndarray:
    r = (np.arange(n, dtype=np.float32) + 0.5) / n
    r = np.sin(r * np.pi / 2) ** 2     # smooth (equal power at the middle)
    return r if rising else r[::-1]


def render(track, handle, pos: int, n: int, cl: list[Clip] | None = None) -> np.ndarray | None:
    """The track's audio from timeline position pos for n samples (mono float32),
    or None where it has none. `handle` is an open soundfile of track.file."""
    cl = clips(track) if cl is None else cl
    out = None
    for c in cl:
        a, b = max(pos, c.start), min(pos + n, c.end)
        if b <= a:
            continue
        try:
            handle.seek(c.src + (a - c.start))
            x = handle.read(b - a, dtype="float32", always_2d=True)[:, 0]
        except Exception:
            continue
        if len(x) == 0:
            continue
        x = x.copy()
        if c.gain_db:
            x *= 10 ** (c.gain_db / 20.0)
        rel0 = a - c.start
        idx = rel0 + np.arange(len(x))
        fin = max(c.fade_in, min(DECLICK, c.len // 4))
        fout = max(c.fade_out, min(DECLICK, c.len // 4))
        if fin > 0 and rel0 < fin:
            m = idx < fin
            x[m] *= np.sin(((idx[m] + 0.5) / fin) * np.pi / 2) ** 2
        tail = c.len - fout
        if fout > 0 and rel0 + len(x) > tail:
            m = idx >= tail
            x[m] *= np.sin(((c.len - idx[m] - 0.5) / fout) * np.pi / 2) ** 2
        if out is None:
            out = np.zeros(n, dtype=np.float32)
        out[a - pos:a - pos + len(x)] += x
    return out
