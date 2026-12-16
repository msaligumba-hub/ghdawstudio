"""A recording session: a folder with session.json and one WAV per track."""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, asdict

SESSION_FILE = "session.ghstudio.json"
AUDIO_DIR = "Audio"

# Names for the CQ-18T's 24 USB channels. Inputs 1-16 are fixed to USB 1-16.
# The four assignable stereo pairs follow (the last pair is Main LR by default).
CQ18T_DEFAULT_NAMES = [f"Input {i}" for i in range(1, 17)] + [
    "Stereo 1 L", "Stereo 1 R", "Stereo 2 L", "Stereo 2 R",
    "Stereo 3 L", "Stereo 3 R", "Main L", "Main R",
]


def default_track_name(ch: int) -> str:
    return CQ18T_DEFAULT_NAMES[ch] if ch < len(CQ18T_DEFAULT_NAMES) else f"Input {ch + 1}"


def db_to_gain(db: float) -> float:
    return 0.0 if db <= -60.0 else 10 ** (db / 20.0)


@dataclass
class Track:
    name: str
    input_channel: int            # 0-based device input
    output_channel: int = -1      # 0-based device output for virtual soundcheck; -1 = none
    file: str = ""                # path relative to the session folder
    offset: int = 0               # start position in samples
    length: int = 0               # length in samples
    volume_db: float = 0.0
    pan: float = 0.0              # -1 left .. +1 right
    mute: bool = False
    solo: bool = False
    armed: bool = True
    color: str = ""
    old_takes: list = field(default_factory=list)
    fx: dict = field(default_factory=dict)      # EQ, compressor, reverb, plugins (see trackfx.py)
    edits: list = field(default_factory=list)   # clips cut from the take (see edit.py); empty = whole take

    @property
    def gain(self) -> float:
        return db_to_gain(self.volume_db)

    def pan_gains(self) -> tuple[float, float]:
        """Constant-power pan law (-3 dB in the centre)."""
        import math
        p = max(-1.0, min(1.0, self.pan))
        angle = (p + 1) * math.pi / 4
        return math.cos(angle), math.sin(angle)

    @property
    def end(self) -> int:
        if not self.file:
            return 0
        if self.edits:
            from .edit import track_end
            return track_end(self)
        return self.offset + self.length


@dataclass
class Session:
    folder: str
    name: str = "Untitled"
    samplerate: int = 48000
    bit_depth: str = "PCM_24"     # or "FLOAT"
    tracks: list[Track] = field(default_factory=list)
    sel_start: int = 0
    sel_end: int = 0
    master_db: float = 0.0
    markers: list = field(default_factory=list)  # [{"pos": samples, "name": str}]

    # ---------- paths ----------
    @property
    def audio_folder(self) -> str:
        return os.path.join(self.folder, AUDIO_DIR)

    def abspath(self, rel: str) -> str:
        return rel if os.path.isabs(rel) else os.path.join(self.folder, rel)

    @property
    def length(self) -> int:
        return max((t.end for t in self.tracks), default=0)

    def any_solo(self) -> bool:
        return any(t.solo for t in self.tracks)

    def audible(self, t: Track) -> bool:
        if t.mute:
            return False
        if self.any_solo():
            return t.solo
        return True

    # ---------- setup ----------
    @classmethod
    def new(cls, folder: str, name: str, samplerate: int, n_inputs: int, bit_depth: str = "PCM_24") -> "Session":
        os.makedirs(os.path.join(folder, AUDIO_DIR), exist_ok=True)
        s = cls(folder=folder, name=name, samplerate=samplerate, bit_depth=bit_depth)
        for ch in range(n_inputs):
            s.tracks.append(Track(name=default_track_name(ch), input_channel=ch, output_channel=ch))
        # Main L/R pans hard left/right by default
        for t in s.tracks:
            if t.name.endswith(" L"):
                t.pan = -1.0
            elif t.name.endswith(" R"):
                t.pan = 1.0
        s.save()
        return s

    def add_track(self, input_channel: int, name: str | None = None) -> Track:
        """A new track recording from `input_channel`, placed in input order."""
        t = Track(name=name or default_track_name(input_channel), input_channel=input_channel,
                  output_channel=input_channel)
        i = len(self.tracks)
        for k, other in enumerate(self.tracks):
            if other.input_channel > input_channel:
                i = k
                break
        self.tracks.insert(i, t)
        return t

    def remove_track(self, track: Track) -> None:
        """Take a track out of the session. Its recordings stay in the Audio folder."""
        self.tracks = [t for t in self.tracks if t is not track]

    def new_take_path(self, track: Track, take_no: int) -> str:
        safe = re.sub(r"[^A-Za-z0-9 _-]+", "", track.name).strip() or f"Ch{track.input_channel + 1}"
        base = f"{track.input_channel + 1:02d} {safe} take{take_no}.wav"
        return os.path.join(AUDIO_DIR, base)

    # ---------- save / load ----------
    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop("folder")
        d["format"] = "GH Studio session"
        d["version"] = 1
        return d

    def save(self) -> None:
        os.makedirs(self.folder, exist_ok=True)
        path = os.path.join(self.folder, SESSION_FILE)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)
        os.replace(tmp, path)

    @classmethod
    def load(cls, folder_or_file: str) -> "Session":
        path = folder_or_file
        if os.path.isdir(path):
            path = os.path.join(path, SESSION_FILE)
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        folder = os.path.dirname(os.path.abspath(path))
        tracks = [Track(**{k: v for k, v in t.items() if k in Track.__dataclass_fields__}) for t in d.get("tracks", [])]
        s = cls(folder=folder,
                name=d.get("name", "Untitled"),
                samplerate=int(d.get("samplerate", 48000)),
                bit_depth=d.get("bit_depth", "PCM_24"),
                tracks=tracks,
                sel_start=int(d.get("sel_start", 0)),
                sel_end=int(d.get("sel_end", 0)),
                master_db=float(d.get("master_db", 0.0)),
                markers=list(d.get("markers", [])))
        return s
