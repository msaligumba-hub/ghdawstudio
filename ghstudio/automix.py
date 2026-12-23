"""Auto mix: rule-based fader, pan and effect settings for the recorded tracks.

It measures each track only while it is sounding and sets the mix from that. It only writes
track settings and the master fader, never audio. No Qt here, so it can be tested alone.
"""
from __future__ import annotations

import copy
import json
import os

import numpy as np
import soundfile as sf

from . import edit, export, trackfx

UNDO_FILE = "automix-undo.json"
ROLES = ("Lead", "Backup", "Speech", "Drums", "Bass", "Guitar", "Keys", "Mute")

# Level of each role after its fader, in dBFS, measured while it is sounding.
# The distances below the lead follow the church's own Reaper mixes (11-29 and 12-06-2026).
TARGET = {"Lead": -28.0, "Speech": -28.0, "Backup": -37.0, "Drums": -44.0,
          "Bass": -39.0, "Guitar": -45.0, "Keys": -39.0}
HPF = {"Lead": 100.0, "Backup": 120.0, "Speech": 100.0, "Guitar": 100.0, "Keys": 80.0}
COMP = {"Lead": 3.0, "Backup": 3.0, "Speech": 3.0, "Drums": 2.0, "Bass": 4.0, "Guitar": 2.0}   # ratio
REVERB = {"Lead": 0.12, "Backup": 0.18, "Keys": 0.10}                                          # mix
FIXED_PAN = {"Lead": 0.0, "Speech": 0.0, "Drums": 0.0, "Bass": 0.0, "Keys": 0.15, "Mute": 0.0}
SPREAD = {"Backup": (-0.35, 0.35, -0.2, 0.2, -0.5, 0.5), "Guitar": (0.4, -0.4)}
PEAK_DB = -1.0
VOICES = ("Lead", "Backup", "Speech")
WIN_S = 0.4             # measuring window
SEG = 25                # windows per section (10 s)
SOLO_DB = 4.0           # lift for the lead guitar while nobody sings or speaks
SOLO_WIN = 10           # shortest such stretch, in windows (4 s)


def guess_role(name: str) -> str:
    n = name.strip().lower()
    if n in ("main l", "main r", "main lr"):
        return "Mute"                     # the stereo bus: mixing it in would double everything
    if n.startswith("stereo ") and n.endswith((" l", " r")):
        return "Keys"
    for role, words in (("Mute", ("talkback", "talk back")),
                        ("Speech", ("lapel", "pastor", "speech", "preach")),
                        ("Drums", ("drum", "kick", "snare", "cajon")),
                        ("Guitar", ("guitar", "gtr")),          # before Lead: "Lead Guitar"
                        ("Bass", ("bass",)),
                        ("Keys", ("organ", "keys", "keyboard", "piano", "synth")),
                        ("Lead", ("main", "lead"))):
        if any(w in n for w in words):
            return role
    return "Backup"


def recorded(session):
    return [t for t in session.tracks if t.file and t.length > 0]


def _db(v: float) -> float:
    return 20.0 * float(np.log10(max(v, 1e-9)))


def _measure(session, track, fx: dict | None = None) -> np.ndarray:
    """RMS of every window of the track, after its cuts and volume changes (and `fx` if given)."""
    block = int(session.samplerate * WIN_S)
    chain = None
    if fx is not None:
        probe = copy.deepcopy(track)
        probe.fx = dict(fx, plugins=[])
        chain = trackfx.chains_for([probe], session.samplerate)[0]
    levels = []
    with sf.SoundFile(session.abspath(track.file)) as h:
        for pos in range(0, track.end, block):
            x = edit.render(track, h, pos, block)
            x = np.zeros(block, np.float32) if x is None else np.pad(x, (0, block - len(x)))
            if chain is not None and chain.active:
                x = chain.process(x)
            levels.append(float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))))
    return np.array(levels)


def _sounding(levels: np.ndarray) -> np.ndarray | None:
    """Which windows have someone singing or playing, or None for a silent track."""
    if not len(levels):
        return None
    db = 20.0 * np.log10(np.maximum(levels, 1e-9))
    top = np.percentile(db, 99)
    if top <= -55:
        return None
    on = db > max(top - 20, -55)
    return on if on.any() else None


def _rms_db(levels: np.ndarray) -> float:
    return _db(float(np.sqrt(np.mean(levels ** 2))))


def _level_sections(track, role: str, levels: np.ndarray, on: np.ndarray, samplerate: int) -> None:
    """Raise quiet 10 s sections and ease loud ones, as volume changes on the timeline.
    Sections where hardly anything sounds are left alone, so bleed isn't turned up."""
    block = int(samplerate * WIN_S)
    lo, hi = (-6.0, 9.0) if role in VOICES else (-4.0, 4.0)
    ref = _rms_db(levels[on])
    edges = [0]                      # at the quietest moment near each 10 s, so steps aren't heard
    for k in range(SEG, len(levels) - SEG // 2, SEG):
        a = k - 5
        edges.append(a + int(np.argmin(levels[a:k + 6])))
    edges.append(len(levels))
    want = []
    for a, b in zip(edges, edges[1:]):
        m = on[a:b]
        enough = m.sum() >= max(3, 0.1 * (b - a))
        want.append(float(np.clip((ref - _rms_db(levels[a:b][m])) * 0.8, lo, hi)) if enough else None)
    steps = [0.0 if v is None else
             round(float(np.median([u for u in want[max(0, i - 1):i + 2] if u is not None])) / 1.5) * 1.5
             for i, v in enumerate(want)]
    i = 0
    while i < len(steps):
        j = i
        while j + 1 < len(steps) and steps[j + 1] == steps[i]:
            j += 1
        if steps[i]:
            edit.change_gain(track, steps[i], edges[i] * block, min(edges[j + 1] * block, track.end))
        i = j + 1


def _singing(session, roles: list[str]) -> np.ndarray:
    """Which windows of the timeline have anyone singing or speaking."""
    heard = np.zeros(0, bool)
    for role, t in zip(roles, session.tracks):
        if role in VOICES and t.file and t.length > 0:
            on = _sounding(_measure(session, t))
            if on is not None:
                n = max(len(heard), len(on))
                heard = np.pad(heard, (0, n - len(heard))) | np.pad(on, (0, n - len(on)))
    return heard


def _lift_solos(track, on: np.ndarray, singing: np.ndarray, samplerate: int) -> None:
    """Raise the stretches where this track plays and nobody sings (intro, instrumental, ending),
    half the lift on the first and last window so it doesn't jump."""
    if not singing.any():                # no voices to go by: the whole song would count
        return
    block = int(samplerate * WIN_S)
    free = ~np.pad(singing[:len(on)], (0, max(0, len(on) - len(singing))))
    edges = np.flatnonzero(np.diff(np.r_[False, free, False].astype(np.int8)))
    for a, b in zip(edges[::2], edges[1::2]):
        if b - a >= SOLO_WIN and on[a:b].mean() >= 0.5:
            edit.change_gain(track, SOLO_DB / 2, int(a) * block, min(int(b) * block, track.end))
            edit.change_gain(track, SOLO_DB / 2, int(a + 1) * block, min(int(b - 1) * block, track.end))


def _tone(session, track, levels: np.ndarray, on: np.ndarray) -> dict:
    """How this voice's sound is spread, from its loudest moments."""
    block = int(session.samplerate * WIN_S)
    loud = [k for k in np.argsort(levels)[::-1][:200] if on[k]]
    power = 0.0
    with sf.SoundFile(session.abspath(track.file)) as h:
        for k in loud:
            x = edit.render(track, h, int(k) * block, block)
            if x is not None and len(x) == block:
                power = power + np.abs(np.fft.rfft(x * np.hanning(block))) ** 2
    f = np.fft.rfftfreq(block, 1 / session.samplerate)
    total = float(np.sum(power)) or 1.0

    def share(a, b):
        return float(np.sum(power[(f >= a) & (f < b)])) / total if np.ndim(power) else 0.0

    db = 20.0 * np.log10(np.maximum(levels[on], 1e-9))
    return {"low": share(80, 250), "mid": share(250, 2000), "presence": share(2000, 6000),
            "top": share(6000, 24000), "range": float(np.percentile(db, 95) - np.percentile(db, 10))}


def _effects(track, role: str, level: float, tone: dict | None = None) -> dict:
    fx = trackfx.settings(track)
    out = copy.deepcopy(trackfx.DEFAULTS)
    out["plugins"] = fx["plugins"]
    if role in HPF:
        out["eq"].update(on=True, hpf_on=True, hpf=HPF[role])
    if role in COMP:
        out["comp"].update(on=True, ratio=COMP[role], threshold=float(round(min(0.0, max(-60.0, level + 3)))),
                           makeup=0.0)
    if role in REVERB:
        out["reverb"].update(on=True, mix=REVERB[role])
    if tone and role in VOICES:                  # each voice gets its own correction
        eq = out["eq"]
        if tone["low"] > 0.30:                   # boomy or muddy
            eq.update(hpf=140.0, mid_freq=250.0, mid_gain=-3.0)
        elif tone["presence"] > 0.22:            # sharp
            eq.update(mid_freq=3000.0, mid_gain=-2.0)
        elif tone["mid"] > 0.88:                 # boxy
            eq.update(mid_freq=800.0, mid_gain=-2.0)
            if tone["top"] < 0.01:               # and dull
                eq.update(high_gain=2.0)
        if tone["range"] > 17:
            out["comp"]["ratio"] = 3.5
    return out


def _saved(session) -> dict | None:
    try:
        with open(_undo_path(session), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _match(rows: list, track) -> dict | None:
    """The saved row for this track: by input, so a rename doesn't lose it."""
    same = [d for d in rows if d["input"] == track.input_channel]
    return next((d for d in same if d["name"] == track.name), same[0] if len(same) == 1 else None)


def plan_mix(session, roles: list[str], progress=None, level_sections: bool = True,
             solos: bool = True) -> dict:
    """What auto mix would set: {track index: settings, "master_db": dB}. Changes nothing.
    `roles` has one entry per session track. `progress` is called with 0..1."""
    todo = [(i, t) for i, t in enumerate(session.tracks) if t.file and t.length > 0]
    saved = _saved(session)
    out, seen = {}, {}
    singing = _singing(session, roles) if solos else None
    for k, (i, original) in enumerate(todo):
        if progress:
            progress(0.7 * k / len(todo))
        role = roles[i]
        t = copy.deepcopy(original)
        row = _match(saved["tracks"], t) if saved else None
        if row and "edits_before" in row and t.edits == row.get("edits_after"):
            t.edits = copy.deepcopy(row["edits_before"])     # don't level on top of the last auto mix
        base = copy.deepcopy(t.edits)
        levels = None if role == "Mute" else _measure(session, t)
        on = None if levels is None else _sounding(levels)
        if on is None:
            out[i] = {"mute": True, "edits": base}
            continue
        if level_sections:
            _level_sections(t, role, levels, on, session.samplerate)
            levels = _measure(session, t)
        if role in SPREAD:
            seen[role] = seen.get(role, 0) + 1
            pan = SPREAD[role][(seen[role] - 1) % len(SPREAD[role])]
        else:
            pan = FIXED_PAN[role]
        if t.name.endswith((" L", " R")):        # one side of a stereo pair stays on its side
            pan = -1.0 if t.name.endswith(" L") else 1.0
        tone = _tone(session, t, levels, on) if role in VOICES else None
        fx = _effects(t, role, _rms_db(levels[on]), tone)
        need = TARGET[role] - _rms_db(_measure(session, t, fx)[on])     # level as heard, after effects
        if level_sections and need > 12:         # past the fader's range: add the rest on the timeline
            edit.change_gain(t, need - 12)
            fx["comp"]["threshold"] = min(0.0, fx["comp"]["threshold"] + need - 12)
        if solos and role == "Guitar" and "lead" in t.name.lower():   # last, so it isn't levelled away
            _lift_solos(t, on, singing, session.samplerate)
        out[i] = {"mute": False, "volume_db": round(min(12.0, max(-60.0, need)), 1), "pan": pan,
                  "fx": fx, "edits": t.edits}
    if not out:
        return {}

    # Master: play a copy of the new mix through once and put its peak at PEAK_DB.
    trial = copy.deepcopy(session)
    trial.master_db = 0.0
    for t in trial.tracks:
        t.solo = False                       # a soloed track must not set the master on its own
    _write(trial, out)
    peak = 0.0
    tracks = export._tracks_for_mix(trial)
    if tracks:
        for block in export._mix_blocks(trial, 0, trial.length, tracks, progress=progress,
                                        progress_span=(0.7, 1.0)):
            peak = max(peak, float(np.abs(block).max()))
    out["master_db"] = round(min(6.0, max(-30.0, PEAK_DB - _db(peak))), 1) if peak else session.master_db
    return out


def _write(session, mix: dict) -> None:
    for i, settings in mix.items():
        if i == "master_db":
            session.master_db = settings
            continue
        t = session.tracks[i]
        for key, value in settings.items():
            setattr(t, key, copy.deepcopy(value))
        trackfx.changed(t)


def _undo_path(session) -> str:
    return os.path.join(session.folder, UNDO_FILE)


def can_undo(session) -> bool:
    return os.path.isfile(_undo_path(session))


def apply(session, mix: dict) -> None:
    """Write a plan onto the session, keeping the settings from before the first auto mix."""
    if not mix:
        return
    before = _saved(session) or {"master_db": session.master_db, "tracks": [
        {"name": t.name, "input": t.input_channel, "volume_db": t.volume_db, "pan": t.pan,
         "mute": t.mute, "fx": copy.deepcopy(t.fx)} for t in session.tracks]}
    for i, settings in mix.items():
        if i == "master_db":
            continue
        t = session.tracks[i]
        row = _match(before["tracks"], t)
        if row is not None and "edits" in settings:
            if "edits_before" not in row or t.edits != row.get("edits_after"):
                row["edits_before"] = copy.deepcopy(t.edits)
            row["edits_after"] = copy.deepcopy(settings["edits"])
    with open(_undo_path(session), "w", encoding="utf-8") as f:
        json.dump(before, f, indent=1)
    _write(session, mix)


def undo(session) -> bool:
    before = _saved(session)
    if before is None:
        return False
    found = 0
    for t in session.tracks:
        d = _match(before["tracks"], t)
        if d is None:
            continue
        found += 1
        t.volume_db, t.pan, t.mute, t.fx = d["volume_db"], d["pan"], d["mute"], d["fx"]
        if "edits_before" in d and t.edits == d.get("edits_after"):   # not edited by hand since
            t.edits = d["edits_before"]
        trackfx.changed(t)
    if not found:
        return False
    session.master_db = before["master_db"]
    os.remove(_undo_path(session))
    return True
