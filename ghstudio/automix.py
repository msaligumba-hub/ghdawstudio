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
TARGET = {"Lead": -28.0, "Speech": -28.0, "Backup": -34.0, "Drums": -33.0,
          "Bass": -33.0, "Guitar": -37.0, "Keys": -37.0}
HPF = {"Lead": 100.0, "Backup": 120.0, "Speech": 100.0, "Guitar": 100.0, "Keys": 80.0}
COMP = {"Lead": 3.0, "Backup": 3.0, "Speech": 3.0, "Drums": 2.0, "Bass": 4.0, "Guitar": 2.0}   # ratio
REVERB = {"Lead": 0.12, "Backup": 0.18, "Keys": 0.10}                                          # mix
FIXED_PAN = {"Lead": 0.0, "Speech": 0.0, "Drums": 0.0, "Bass": 0.0, "Keys": 0.15, "Mute": 0.0}
SPREAD = {"Backup": (-0.35, 0.35, -0.2, 0.2, -0.5, 0.5), "Guitar": (0.4, -0.4)}
PEAK_DB = -1.0


def guess_role(name: str) -> str:
    n = name.strip().lower()
    if n in ("main l", "main r", "main lr"):
        return "Mute"                     # the stereo bus: mixing it in would double everything
    if n.startswith("stereo ") and n.endswith((" l", " r")):
        return "Keys"
    for role, words in (("Mute", ("talkback",)),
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


def _active_db(session, track) -> float | None:
    """RMS level while the track is sounding, or None if it is silent."""
    block = int(session.samplerate * 0.4)
    levels = []
    with sf.SoundFile(session.abspath(track.file)) as h:
        for pos in range(0, track.end, block):
            x = edit.render(track, h, pos, block)
            levels.append(0.0 if x is None else float(np.sqrt(np.mean(np.square(x, dtype=np.float64)))))
    if not levels:
        return None
    db = np.array([_db(v) for v in levels])
    top = np.percentile(db, 99)
    if top <= -55:
        return None
    on = np.array(levels)[db > max(top - 20, -55)]
    return _db(float(np.sqrt(np.mean(on ** 2)))) if on.size else None


def _effects(track, role: str, level: float) -> dict:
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
    return out


def plan_mix(session, roles: list[str], progress=None) -> dict:
    """What auto mix would set: {track index: settings, "master_db": dB}. Changes nothing.
    `roles` has one entry per session track. `progress` is called with 0..1."""
    todo = [(i, t) for i, t in enumerate(session.tracks) if t.file and t.length > 0]
    out, seen = {}, {}
    for k, (i, t) in enumerate(todo):
        if progress:
            progress(0.5 * k / len(todo))
        role = roles[i]
        level = None if role == "Mute" else _active_db(session, t)
        if level is None:
            out[i] = {"mute": True}
            continue
        if role in SPREAD:
            seen[role] = seen.get(role, 0) + 1
            pan = SPREAD[role][(seen[role] - 1) % len(SPREAD[role])]
        else:
            pan = FIXED_PAN[role]
        if t.name.endswith((" L", " R")):        # one side of a stereo pair stays on its side
            pan = -1.0 if t.name.endswith(" L") else 1.0
        vol = round(min(12.0, max(-60.0, TARGET[role] - level)), 1)
        out[i] = {"mute": False, "volume_db": vol, "pan": pan, "fx": _effects(t, role, level)}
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
                                        progress_span=(0.5, 1.0)):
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
    if not can_undo(session):
        before = {"master_db": session.master_db,
                  "tracks": [{"name": t.name, "input": t.input_channel, "volume_db": t.volume_db,
                              "pan": t.pan, "mute": t.mute, "fx": t.fx} for t in session.tracks]}
        with open(_undo_path(session), "w", encoding="utf-8") as f:
            json.dump(before, f, indent=1)
    _write(session, mix)


def undo(session) -> bool:
    try:
        with open(_undo_path(session), encoding="utf-8") as f:
            before = json.load(f)
    except (OSError, ValueError):
        return False
    # Match by input, so renaming a track doesn't lose it; the name only settles shared inputs.
    by_input = {}
    for d in before["tracks"]:
        by_input.setdefault(d["input"], []).append(d)
    found = 0
    for t in session.tracks:
        same = by_input.get(t.input_channel, [])
        d = next((d for d in same if d["name"] == t.name), same[0] if len(same) == 1 else None)
        if d:
            found += 1
            t.volume_db, t.pan, t.mute, t.fx = d["volume_db"], d["pan"], d["mute"], d["fx"]
            trackfx.changed(t)
    if not found:
        return False
    session.master_db = before["master_db"]
    os.remove(_undo_path(session))
    return True
