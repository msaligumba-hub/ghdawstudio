"""Import a Reaper project (.rpp) as a GH Studio session.

Brings in track names, audio placement, cuts, trims, item volume and fades, fader, pan, mute,
solo and master volume. Plugins, envelopes and stretched items don't carry over. The audio is
used where it is, not copied, and the Reaper files are never changed.
"""
from __future__ import annotations

import math
import os
import re
import shlex

import soundfile as sf

from . import edit
from .session import Session, Track, SESSION_FILE


def _parse(text: str) -> list:
    """The file as nested blocks: each is [words, children], a plain line is (words,)."""
    root: list = [["ROOT"], []]
    stack = [root]
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if line == ">":
            if len(stack) > 1:
                stack.pop()
            continue
        block = line.startswith("<")
        body = line[1:] if block else line
        try:
            lex = shlex.shlex(body, posix=True)
            lex.whitespace_split, lex.commenters, lex.escape = True, "", ""   # keep Windows backslashes
            lex.quotes = "\"'`"
            words = list(lex)
        except ValueError:                              # plugin data and the like
            words = body.split()
        if not words:
            continue
        if block:
            node = [words, []]
            stack[-1][1].append(node)
            stack.append(node)
        else:
            stack[-1][1].append((words,))
    return root[1]


def _blocks(node, name):
    return [c for c in node[1] if isinstance(c, list) and c[0][0] == name]


def _value(node, key, default=None):
    for c in node[1]:
        if isinstance(c, tuple) and c[0][0] == key:
            return c[0][1:]
    return default


def _num(node, key, i=0, default=0.0) -> float:
    v = _value(node, key)
    try:
        return float(v[i])
    except (TypeError, IndexError, ValueError):
        return default


def _to_db(linear: float, low: float, high: float) -> float:
    return round(max(low, min(high, 20 * math.log10(linear))), 2) if linear > 0 else low


def _file_name_label(path: str) -> str:
    """"02-Lead Vocal-261122_0937.wav" -> "Lead Vocal" ("" if there's no name in it)."""
    m = re.match(r"\d+-(.+)-\d{6}_\d{4}", os.path.basename(path))
    return m.group(1) if m else ""


def import_project(rpp: str, folder: str) -> tuple[Session, list[str]]:
    """Create a session in `folder` from the project. Returns it and notes on what was left out."""
    with open(rpp, encoding="utf-8", errors="replace") as f:
        top = _parse(f.read())
    project = next((n for n in top if isinstance(n, list) and n[0][0] == "REAPER_PROJECT"), None)
    if project is None:
        raise ValueError("This isn't a Reaper project file.")
    base = os.path.dirname(os.path.abspath(rpp))
    notes, rate, tracks, plugins = [], 0, [], 0
    for number, rt in enumerate(_blocks(project, "TRACK")):
        title = " ".join(_value(rt, "NAME", []) or [])
        files: dict[str, tuple[Track, list]] = {}
        plugins += sum(len(c[1]) > 0 for c in _blocks(rt, "FXCHAIN"))
        for item in _blocks(rt, "ITEM"):
            if _num(item, "MUTE") == 1:
                continue
            source = _blocks(item, "SOURCE")
            path = _value(source[0], "FILE") if source else None
            if not path:
                notes.append(f"Track {number + 1}: an item without an audio file was left out.")
                continue
            path = path[0] if os.path.isabs(path[0]) else os.path.join(base, path[0].replace("\\", os.sep))
            try:
                info = sf.info(path)
            except Exception:
                notes.append(f"Track {number + 1}: couldn't open {os.path.basename(path)}.")
                continue
            rate = rate or info.samplerate
            if info.samplerate != rate or abs(_num(item, "PLAYRATE", default=1.0) - 1) > 1e-6:
                notes.append(f"Track {number + 1}: {os.path.basename(path)} has another speed or sample rate.")
                continue
            if path not in files:
                name = title or _file_name_label(path) or f"Input {number + 1}"
                files[path] = (Track(name=name if not files else f"{name} ({len(files) + 1})",
                                     input_channel=number, output_channel=number, file=path,
                                     length=info.frames), [])
            src = int(round(_num(item, "SOFFS") * rate))
            length = min(int(round(_num(item, "LENGTH") * rate)), info.frames - src)
            gain = _num(item, "VOLPAN", 0, 1.0) * _num(item, "VOLPAN", 2, 1.0)
            files[path][1].append(edit.Clip(int(round(_num(item, "POSITION") * rate)), src, length,
                                            _to_db(abs(gain), -60.0, 36.0),
                                            int(_num(item, "FADEIN", 1) * rate),
                                            int(_num(item, "FADEOUT", 1) * rate)))
        for track, clips in files.values():
            track.volume_db = _to_db(_num(rt, "VOLPAN", 0, 1.0), -60.0, 12.0)
            track.pan = max(-1.0, min(1.0, _num(rt, "VOLPAN", 1)))
            track.mute = _num(rt, "MUTESOLO", 0) == 1
            track.solo = _num(rt, "MUTESOLO", 1) > 0
            track.armed = False               # so pressing Record doesn't replace the imported take
            edit.set_clips(track, clips)
            tracks.append(track)
    if not tracks:
        raise ValueError("No audio was found for this project. Is its Media folder there?\n\n" +
                         "\n".join(notes[:8]))
    if plugins:
        notes.append("Reaper's plugins don't carry over. Use Auto mix or add effects again.")
    master = _num(project, "MASTER_VOLUME", 0, 1.0)
    if master <= 0:
        master = 1.0
        notes.append("The Reaper master was turned all the way down, so it's set to 0 dB here.")
    os.makedirs(os.path.join(folder, "Audio"), exist_ok=True)
    session = Session(folder=folder, name=os.path.splitext(os.path.basename(rpp))[0], samplerate=rate,
                      tracks=tracks, master_db=_to_db(master, -30.0, 6.0))
    if os.path.exists(os.path.join(folder, SESSION_FILE)):
        raise ValueError("There is already a session in that folder.")
    session.save()
    return session, notes
