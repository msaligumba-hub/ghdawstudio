"""Effects on recorded tracks: EQ, compressor, reverb and VST3 plugins.

They change what you hear when a recording plays back (also through virtual soundcheck)
and what is exported. They never touch the live sound or the WAV files on disk.
The audio work is done by Spotify's Pedalboard library; without it the effects are off
and GH Studio works as before.

A track's settings live in Track.fx, a plain dict saved in the session file:

    {"eq": {...}, "comp": {...}, "reverb": {...}, "plugins": [{"path", "name", "on", "state"}]}
"""
from __future__ import annotations

import base64
import copy
import json
import threading

import numpy as np

try:
    import pedalboard as _pb
    AVAILABLE = True
    IMPORT_ERROR = ""
except Exception as exc:          # not installed, or no build for this computer
    _pb = None
    AVAILABLE = False
    IMPORT_ERROR = str(exc)


DEFAULTS = {
    "eq": {"on": False, "hpf_on": False, "hpf": 80.0,
           "low_gain": 0.0, "low_freq": 120.0,
           "mid_gain": 0.0, "mid_freq": 1000.0, "mid_q": 1.0,
           "high_gain": 0.0, "high_freq": 8000.0},
    "comp": {"on": False, "threshold": -18.0, "ratio": 3.0, "attack": 10.0, "release": 120.0, "makeup": 0.0},
    "reverb": {"on": False, "size": 0.5, "damping": 0.5, "mix": 0.25},
}

_vst_lock = threading.Lock()
_rev: dict[int, int] = {}


def changed(track):
    """Call after changing track.fx, so playback picks the change up."""
    _rev[id(track)] = _rev.get(id(track), 0) + 1


def settings(track) -> dict:
    """The track's effect settings with every key filled in (also fixes old or hand-edited files)."""
    fx = track.fx if isinstance(getattr(track, "fx", None), dict) else {}
    out = {}
    for sec, d in DEFAULTS.items():
        cur = fx.get(sec) if isinstance(fx.get(sec), dict) else {}
        out[sec] = {k: type(v)(cur.get(k, v)) if isinstance(cur.get(k, v), (int, float, bool)) else v
                    for k, v in d.items()}
    plugs = []
    for p in fx.get("plugins", []) if isinstance(fx.get("plugins"), list) else []:
        if isinstance(p, dict) and p.get("path"):
            plugs.append({"path": str(p["path"]), "name": str(p.get("name") or p["path"]),
                          "on": bool(p.get("on", True)), "state": str(p.get("state") or "")})
    out["plugins"] = plugs
    return out


def is_active(track) -> bool:
    """True if any effect on this track is switched on."""
    fx = settings(track)
    return (fx["eq"]["on"] or fx["comp"]["on"] or fx["reverb"]["on"]
            or any(p["on"] for p in fx["plugins"]))


def summary(track) -> str:
    fx = settings(track)
    parts = [n for n, on in (("EQ", fx["eq"]["on"]), ("Comp", fx["comp"]["on"]), ("Reverb", fx["reverb"]["on"])) if on]
    parts += [p["name"] for p in fx["plugins"] if p["on"]]
    return ", ".join(parts)


# ---------------------------------------------------------------- VST3 plugins
def installed_vst3() -> list[str]:
    """VST3 plugins in the usual Windows folders (empty elsewhere or without Pedalboard)."""
    if not AVAILABLE:
        return []
    try:
        return sorted(set(_pb.VST3Plugin.installed_plugins))
    except Exception:
        return []


def load_vst3(path: str, state: str = ""):
    """Load a VST3 plugin, restoring its saved settings. Raises on failure."""
    if not AVAILABLE:
        raise RuntimeError("Plugins need the Pedalboard library, which isn't available here.")
    with _vst_lock:
        names = []
        try:
            names = _pb.VST3Plugin.get_plugin_names_for_file(path)
        except Exception:
            pass
        plug = _pb.VST3Plugin(path, plugin_name=names[0]) if len(names) > 1 else _pb.VST3Plugin(path)
        if state:
            try:
                plug.raw_state = base64.b64decode(state)
            except Exception:
                pass
        return plug


def plugin_state(plug) -> str:
    try:
        return base64.b64encode(bytes(plug.raw_state)).decode("ascii")
    except Exception:
        return ""


def plugin_name(plug, path: str) -> str:
    try:
        return plug.name or path
    except Exception:
        return path


# ---------------------------------------------------------------- the processing chain
class TrackChain:
    """Processes one track's audio block by block, keeping filter and reverb state between
    blocks. Call sync() before each block so changes made in the Effects window are heard."""

    def __init__(self, track, samplerate: int):
        self.track = track
        self.sr = int(samplerate)
        self._sig = None
        self._seen = -1
        self._struct = None
        self._board = None
        self._objs = {}
        self._vst_cache = {}       # (path, state) -> plugin
        self._stereo = False
        self.error = ""
        self.sync()

    @property
    def active(self) -> bool:
        return self._board is not None

    def sync(self):
        rev = _rev.get(id(self.track), 0)
        if rev == self._seen:
            return
        self._seen = rev
        fx = settings(self.track)
        sig = json.dumps(fx, sort_keys=True)
        if sig == self._sig:
            return
        self._sig = sig
        struct = (fx["eq"]["on"], fx["eq"]["hpf_on"], fx["comp"]["on"], fx["reverb"]["on"],
                  tuple((p["path"], p["state"]) for p in fx["plugins"] if p["on"]))
        if struct == self._struct and self._board is not None:
            self._set_params(fx)
            return
        self._struct = struct
        self._build(fx)

    def _build(self, fx):
        self._objs = {}
        self._board = None
        if not AVAILABLE:
            return
        chain = []
        eq, comp, rv = fx["eq"], fx["comp"], fx["reverb"]
        if eq["on"]:
            if eq["hpf_on"]:
                self._objs["hpf"] = _pb.HighpassFilter(cutoff_frequency_hz=eq["hpf"])
                chain.append(self._objs["hpf"])
            self._objs["low"] = _pb.LowShelfFilter(cutoff_frequency_hz=eq["low_freq"], gain_db=eq["low_gain"], q=0.707)
            self._objs["mid"] = _pb.PeakFilter(cutoff_frequency_hz=eq["mid_freq"], gain_db=eq["mid_gain"], q=eq["mid_q"])
            self._objs["high"] = _pb.HighShelfFilter(cutoff_frequency_hz=eq["high_freq"], gain_db=eq["high_gain"], q=0.707)
            chain += [self._objs["low"], self._objs["mid"], self._objs["high"]]
        if comp["on"]:
            self._objs["comp"] = _pb.Compressor(threshold_db=comp["threshold"], ratio=max(1.0, comp["ratio"]),
                                                attack_ms=comp["attack"], release_ms=comp["release"])
            self._objs["makeup"] = _pb.Gain(gain_db=comp["makeup"])
            chain += [self._objs["comp"], self._objs["makeup"]]
        self._stereo = False
        cache = {}
        for p in fx["plugins"]:
            if not p["on"]:
                continue
            key = (p["path"], p["state"])
            plug = self._vst_cache.get(key)
            if plug is None:
                try:
                    plug = load_vst3(p["path"], p["state"])
                except Exception as exc:
                    self.error = f"{p['name']}: {exc}"
                    continue
            cache[key] = plug
            chain.append(plug)
            self._stereo = True       # most plugins expect stereo in and out
        self._vst_cache = cache
        if rv["on"]:
            self._objs["reverb"] = _pb.Reverb(room_size=rv["size"], damping=rv["damping"],
                                              wet_level=rv["mix"], dry_level=1.0 - rv["mix"] * 0.5, width=1.0)
            chain.append(self._objs["reverb"])
        if chain:
            self._board = _pb.Pedalboard(chain)

    def _set_params(self, fx):
        o, eq, comp, rv = self._objs, fx["eq"], fx["comp"], fx["reverb"]
        try:
            if "hpf" in o:
                o["hpf"].cutoff_frequency_hz = eq["hpf"]
            if "low" in o:
                o["low"].cutoff_frequency_hz, o["low"].gain_db = eq["low_freq"], eq["low_gain"]
                o["mid"].cutoff_frequency_hz, o["mid"].gain_db, o["mid"].q = eq["mid_freq"], eq["mid_gain"], eq["mid_q"]
                o["high"].cutoff_frequency_hz, o["high"].gain_db = eq["high_freq"], eq["high_gain"]
            if "comp" in o:
                c = o["comp"]
                c.threshold_db, c.ratio = comp["threshold"], max(1.0, comp["ratio"])
                c.attack_ms, c.release_ms = comp["attack"], comp["release"]
                o["makeup"].gain_db = comp["makeup"]
            if "reverb" in o:
                r = o["reverb"]
                r.room_size, r.damping = rv["size"], rv["damping"]
                r.wet_level, r.dry_level = rv["mix"], 1.0 - rv["mix"] * 0.5
        except Exception:
            self._build(fx)

    def process(self, x: np.ndarray) -> np.ndarray:
        """x: mono float32 block. Returns a processed block of the same length."""
        if self._board is None or len(x) == 0:
            return x
        try:
            if self._stereo:
                y = self._board(np.stack([x, x]), self.sr, reset=False)
                y = y.mean(axis=0) if y.ndim == 2 else y
            else:
                y = self._board(x[np.newaxis, :], self.sr, reset=False)[0]
            y = np.asarray(y, dtype=np.float32)
            if len(y) != len(x):
                z = np.zeros(len(x), dtype=np.float32)
                z[:min(len(x), len(y))] = y[:len(x)]
                y = z
            return y
        except Exception as exc:
            self.error = str(exc)
            return x


def chains_for(tracks, samplerate) -> list:
    """A TrackChain for each track (None for all when Pedalboard isn't available). A chain
    with nothing switched on passes the audio straight through."""
    return [TrackChain(t, samplerate) if AVAILABLE else None for t in tracks]


def default_fx() -> dict:
    return copy.deepcopy(DEFAULTS) | {"plugins": []}
