"""Offline rendering: stereo mixdown (WAV / MP3) and stems."""
from __future__ import annotations

import os
import re
import threading

import numpy as np
import soundfile as sf

from .session import Session, Track, db_to_gain
from . import trackfx

BLOCK = 65536


class Cancelled(Exception):
    pass


def _read(h: sf.SoundFile, t: Track, pos: int, n: int) -> np.ndarray | None:
    rel = pos - t.offset
    a, b = max(rel, 0), min(rel + n, t.length)
    if b <= a:
        return None
    h.seek(a)
    x = h.read(b - a, dtype="float32", always_2d=True)[:, 0]
    out = np.zeros(n, dtype=np.float32)
    out[a - rel:a - rel + len(x)] = x
    return out


def _range(session: Session, start: int | None, end: int | None) -> tuple[int, int]:
    s = 0 if start is None else max(0, start)
    e = session.length if end is None else min(end, session.length)
    if e <= s:
        raise ValueError("Nothing to export in that range.")
    return s, e


def _tracks_for_mix(session: Session) -> list[Track]:
    return [t for t in session.tracks if t.file and t.length > 0 and session.audible(t)]


def _mix_blocks(session: Session, start: int, end: int, tracks: list[Track], cancel=None, progress=None,
                progress_span=(0.0, 1.0)):
    master = db_to_gain(session.master_db)
    handles = [sf.SoundFile(session.abspath(t.file)) for t in tracks]
    chains = trackfx.chains_for(tracks, session.samplerate)
    try:
        total = end - start
        pos = start
        while pos < end:
            if cancel is not None and cancel.is_set():
                raise Cancelled()
            n = min(BLOCK, end - pos)
            mix = np.zeros((n, 2), dtype=np.float32)
            for t, h, ch in zip(tracks, handles, chains):
                x = _read(h, t, pos, n)
                if ch is not None and ch.active:
                    x = ch.process(np.zeros(n, dtype=np.float32) if x is None else x)   # zeros let reverb ring out
                if x is None:
                    continue
                l, r = t.pan_gains()
                g = t.gain * master
                mix[:, 0] += x * (g * l)
                mix[:, 1] += x * (g * r)
            yield mix
            pos += n
            if progress:
                a, b = progress_span
                progress(a + (b - a) * (pos - start) / total)
    finally:
        for h in handles:
            h.close()


def export_mix(session: Session, wav_path: str | None = None, mp3_path: str | None = None,
               start: int | None = None, end: int | None = None, normalize: bool = False,
               mp3_kbps: int = 320, cancel: threading.Event | None = None, progress=None) -> list[str]:
    """Write a stereo mix of the audible tracks. Returns the files written."""
    start, end = _range(session, start, end)
    tracks = _tracks_for_mix(session)
    if not tracks:
        raise ValueError("No audible tracks to export (all muted or empty).")
    gain = 1.0
    span = (0.0, 1.0)
    if normalize:
        peak = 0.0
        for mix in _mix_blocks(session, start, end, tracks, cancel, progress, (0.0, 0.5)):
            peak = max(peak, float(np.abs(mix).max()) if mix.size else 0.0)
        if peak > 0:
            gain = 10 ** (-1.0 / 20) / peak   # peak at -1 dBFS
        span = (0.5, 1.0)

    written = []
    wav = sf.SoundFile(wav_path, "w", samplerate=session.samplerate, channels=2, subtype="PCM_24") if wav_path else None
    enc = None
    mp3 = None
    if mp3_path:
        import lameenc
        enc = lameenc.Encoder()
        enc.set_bit_rate(int(mp3_kbps))
        enc.set_in_sample_rate(int(session.samplerate))
        enc.set_channels(2)
        enc.set_quality(2)
        mp3 = open(mp3_path, "wb")
    try:
        for mix in _mix_blocks(session, start, end, tracks, cancel, progress, span):
            mix *= gain
            np.clip(mix, -1.0, 1.0, out=mix)
            if wav is not None:
                wav.write(mix)
            if enc is not None:
                pcm = (mix * 32767.0).astype("<i2")
                mp3.write(enc.encode(pcm.tobytes()))
        if enc is not None:
            mp3.write(enc.flush())
    except Exception:
        for f, p in ((wav, wav_path), (mp3, mp3_path)):
            if f is not None:
                f.close()
                try:
                    os.remove(p)
                except OSError:
                    pass
        raise
    if wav is not None:
        wav.close()
        written.append(wav_path)
    if mp3 is not None:
        mp3.close()
        written.append(mp3_path)
    return written


def export_stems(session: Session, folder: str, start: int | None = None, end: int | None = None,
                 with_mix_settings: bool = True, include_muted: bool = False,
                 cancel: threading.Event | None = None, progress=None) -> list[str]:
    """One WAV per track, all the same length so they line up in any DAW.

    with_mix_settings=True  -> stereo files with each track's volume, pan and effects
    with_mix_settings=False -> mono files exactly as recorded
    """
    start, end = _range(session, start, end)
    tracks = [t for t in session.tracks if t.file and t.length > 0 and (include_muted or not t.mute)]
    if not tracks:
        raise ValueError("No tracks with audio to export.")
    os.makedirs(folder, exist_ok=True)
    written = []
    total = len(tracks)
    for i, t in enumerate(tracks):
        safe = re.sub(r'[\\/:*?"<>|]+', "", t.name).strip() or f"Track {i + 1}"
        path = os.path.join(folder, f"{i + 1:02d} {safe}.wav")
        ch = 2 if with_mix_settings else 1
        l, r = t.pan_gains()
        g = t.gain
        chain = trackfx.TrackChain(t, session.samplerate) if (with_mix_settings and trackfx.AVAILABLE) else None
        with sf.SoundFile(session.abspath(t.file)) as h, \
                sf.SoundFile(path, "w", samplerate=session.samplerate, channels=ch, subtype="PCM_24") as out:
            pos = start
            while pos < end:
                if cancel is not None and cancel.is_set():
                    out.close()
                    os.remove(path)
                    raise Cancelled()
                n = min(BLOCK, end - pos)
                x = _read(h, t, pos, n)
                if x is None:
                    x = np.zeros(n, dtype=np.float32)
                if chain is not None and chain.active:
                    x = chain.process(x)
                if with_mix_settings:
                    y = np.stack([x * g * l, x * g * r], axis=1)
                else:
                    y = x
                out.write(np.clip(y, -1.0, 1.0))
                pos += n
                if progress:
                    progress((i + (pos - start) / (end - start)) / total)
        written.append(path)
    return written
