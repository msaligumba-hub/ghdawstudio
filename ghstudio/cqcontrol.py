"""Live control of an Allen & Heath CQ mixer.

Uses Allen & Heath's published "CQ MIDI Protocol" (V1.2): NRPN messages on
MIDI channel 1, sent over the network to TCP port 51325, or over USB MIDI.

Parameter addresses are 14-bit numbers (MSB*128 + LSB). Source numbering
follows the protocol: Inputs 1-16 are 0-15, Stereo 1 = 24, Stereo 2 = 26,
USB = 28, Bluetooth = 30, FX returns 1-4 = 60-63.
"""
from __future__ import annotations

import queue
import socket
import threading
import time
from dataclasses import dataclass

TCP_PORT = 51325

# ---------------------------------------------------------------- sources & addresses
@dataclass(frozen=True)
class Source:
    key: str        # "ip1", "st1", "usb", "bt", "fx1"
    label: str
    index: int      # protocol source number


SOURCES: list[Source] = (
    [Source(f"ip{i}", f"Ip {i}", i - 1) for i in range(1, 17)]
    + [Source("st1", "ST 1", 24), Source("st2", "ST 2", 26), Source("usb", "USB", 28), Source("bt", "BT", 30)]
    + [Source(f"fx{i}", f"FX {i}", 59 + i) for i in range(1, 5)]
)

# Mixes a channel fader can control ("sends on fader")
MIXES = ["Main LR"] + [f"Out {k}" for k in range(1, 7)] + [f"FX {k}" for k in range(1, 5)]


def addr(msb: int, lsb: int) -> int:
    return (msb << 7) | lsb


def split(param: int) -> tuple[int, int]:
    return (param >> 7) & 0x7F, param & 0x7F


def level_param(src: Source, mix: str) -> int | None:
    """Address of the level of `src` into `mix`."""
    s = src.index
    if mix == "Main LR":
        return addr(0x40, 0) + s
    if mix.startswith("Out "):
        k = int(mix[4:]) - 1
        return addr(0x40, 0x44) + 12 * s + k
    if mix.startswith("FX "):
        if src.key.startswith("fx"):
            return None          # FX returns can't feed FX sends
        k = int(mix[3:]) - 1
        return addr(0x4C, 0x14) + 4 * s + k
    return None


def pan_param(src: Source) -> int:
    """Pan/balance of `src` in Main LR."""
    return addr(0x50, 0) + src.index


def mute_param(src: Source) -> int:
    if src.key.startswith("fx"):
        return addr(0x00, 0x51) + (src.index - 60)
    return addr(0x00, 0) + src.index


def master_level_param(mix: str) -> int:
    if mix == "Main LR":
        return addr(0x4F, 0x00)
    if mix.startswith("Out "):
        return addr(0x4F, 0x00) + int(mix[4:])
    return addr(0x4F, 0x0C) + int(mix[3:])          # FX 1 = 4F 0D


def master_mute_param(mix: str) -> int | None:
    if mix == "Main LR":
        return addr(0x00, 0x44)
    if mix.startswith("Out "):
        return addr(0x00, 0x44) + int(mix[4:])      # Out 1 = 00 45
    return None                                      # FX send masters have no mute in the protocol


def dca_level_param(n: int) -> int:
    return addr(0x4F, 0x20) + (n - 1)


def dca_mute_param(n: int) -> int:
    return addr(0x02, 0x00) + (n - 1)


def mute_group_param(n: int) -> int:
    return addr(0x04, 0x00) + (n - 1)


# ---------------------------------------------------------------- value encoding
# Example level values from the protocol document: dB -> (VC, VF)
_LEVEL_TABLE = [
    (-89, 0x01, 0x40), (-85, 0x02, 0x00), (-80, 0x02, 0x40), (-75, 0x03, 0x40), (-70, 0x04, 0x00),
    (-65, 0x05, 0x00), (-60, 0x06, 0x00), (-55, 0x07, 0x00), (-50, 0x08, 0x00), (-45, 0x0C, 0x00),
    (-40, 0x0F, 0x40), (-38, 0x12, 0x40), (-36, 0x15, 0x40), (-35, 0x17, 0x00), (-34, 0x19, 0x00),
    (-33, 0x1A, 0x40), (-32, 0x1C, 0x00), (-31, 0x1D, 0x40), (-30, 0x1F, 0x00), (-29, 0x20, 0x40),
    (-28, 0x22, 0x00), (-27, 0x23, 0x40), (-26, 0x25, 0x00), (-25, 0x26, 0x40), (-24, 0x28, 0x40),
    (-23, 0x2A, 0x00), (-22, 0x2B, 0x40), (-21, 0x2D, 0x00), (-20, 0x2E, 0x40), (-19, 0x30, 0x00),
    (-18, 0x31, 0x40), (-17, 0x33, 0x00), (-16, 0x34, 0x40), (-15, 0x36, 0x00), (-14, 0x38, 0x00),
    (-13, 0x39, 0x40), (-12, 0x3B, 0x00), (-11, 0x3C, 0x40), (-10, 0x3E, 0x00), (-9, 0x41, 0x40),
    (-8, 0x44, 0x40), (-7, 0x48, 0x00), (-6, 0x4B, 0x00), (-5, 0x4E, 0x40), (-4, 0x52, 0x40),
    (-3, 0x56, 0x40), (-2, 0x5A, 0x00), (-1, 0x5E, 0x00), (0, 0x62, 0x00), (1, 0x65, 0x40),
    (2, 0x69, 0x00), (3, 0x6C, 0x40), (4, 0x70, 0x00), (5, 0x73, 0x40), (6, 0x75, 0x40),
    (7, 0x78, 0x00), (8, 0x7A, 0x40), (9, 0x7D, 0x00), (10, 0x7F, 0x40),
]
_LV_DB = [d for d, _, _ in _LEVEL_TABLE]
_LV_VAL = [(c << 7) | f for _, c, f in _LEVEL_TABLE]
MIN_DB = -89.0
MAX_DB = 10.0


def db_to_value(db: float | None) -> int:
    """14-bit level value for a dB setting (None or below -89 dB = off)."""
    if db is None or db < MIN_DB:
        return 0
    db = min(db, MAX_DB)
    for i in range(1, len(_LV_DB)):
        if db <= _LV_DB[i]:
            d0, d1 = _LV_DB[i - 1], _LV_DB[i]
            v0, v1 = _LV_VAL[i - 1], _LV_VAL[i]
            return int(round(v0 + (v1 - v0) * (db - d0) / (d1 - d0)))
    return _LV_VAL[-1]


def value_to_db(value: int) -> float | None:
    """dB for a 14-bit level value (None = -inf)."""
    if value < _LV_VAL[0]:
        return None
    for i in range(1, len(_LV_VAL)):
        if value <= _LV_VAL[i]:
            v0, v1 = _LV_VAL[i - 1], _LV_VAL[i]
            d0, d1 = _LV_DB[i - 1], _LV_DB[i]
            return d0 + (d1 - d0) * (value - v0) / (v1 - v0)
    return MAX_DB


def pan_to_value(pan: float) -> int:
    """pan -1 (full left) .. 0 (centre) .. +1 (full right) -> 14-bit value."""
    pan = max(-1.0, min(1.0, pan))
    return max(0, min(16383, int(round(8192 + pan * 8192))))


def value_to_pan(value: int) -> float:
    return max(-1.0, min(1.0, (value - 8192) / 8192))


def nrpn_bytes(param: int, value: int) -> bytes:
    msb, lsb = split(param)
    return bytes([0xB0, 0x63, msb, 0xB0, 0x62, lsb, 0xB0, 0x06, (value >> 7) & 0x7F, 0xB0, 0x26, value & 0x7F])


def get_bytes(param: int) -> bytes:
    msb, lsb = split(param)
    return bytes([0xB0, 0x63, msb, 0xB0, 0x62, lsb, 0xB0, 0x60, 0x7F])


def scene_bytes(scene: int) -> bytes:
    """Recall a saved scene (1-based)."""
    return bytes([0xB0, 0x00, 0x00, 0xC0, (scene - 1) & 0x7F])


def soft_key_bytes(key: int, pressed: bool) -> bytes:
    """Press (Note On, velocity 7F) or release (Note Off) soft key 1-3."""
    note = 0x30 + (key - 1)
    return bytes([0x90, note, 0x7F]) if pressed else bytes([0x80, note, 0x00])


def mute_value(on: bool) -> int:
    return 1 if on else 0


class NrpnParser:
    """Turns a MIDI byte stream (running status allowed) into (param, value) updates."""

    def __init__(self):
        self.status = 0
        self.data: list[int] = []
        self.msb = self.lsb = None
        self.vc = 0

    def feed(self, data: bytes):
        out = []
        for b in data:
            if b >= 0xF8:            # realtime bytes can appear anywhere
                continue
            if b & 0x80:
                self.status = b
                self.data = []
                continue
            if not self.status:
                continue
            self.data.append(b)
            kind = self.status & 0xF0
            need = 1 if kind in (0xC0, 0xD0) else 2
            if self.status >= 0xF0:
                self.data = []
                continue
            if len(self.data) < need:
                continue
            if kind == 0xB0:
                cc, v = self.data
                if cc == 0x63:
                    self.msb = v
                elif cc == 0x62:
                    self.lsb = v
                elif cc == 0x06:
                    self.vc = v
                elif cc == 0x26 and self.msb is not None and self.lsb is not None:
                    out.append((addr(self.msb, self.lsb), (self.vc << 7) | v))
            self.data = []
        return out


# ---------------------------------------------------------------- connections
class _Transport:
    def send(self, data: bytes): ...
    def recv(self, timeout: float) -> bytes: ...
    def close(self): ...


class TcpTransport(_Transport):
    def __init__(self, host: str, port: int = TCP_PORT, timeout: float = 3.0):
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.name = f"{host}:{port}"

    def send(self, data: bytes):
        self.sock.sendall(data)

    def recv(self, timeout: float) -> bytes:
        self.sock.settimeout(timeout)
        try:
            d = self.sock.recv(4096)
        except socket.timeout:
            return b""
        if not d:
            raise ConnectionError("The mixer closed the connection.")
        return d

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass


def list_midi_ports() -> tuple[list[str], list[str]]:
    try:
        import rtmidi
    except Exception:
        return [], []
    try:
        return rtmidi.MidiIn().get_ports(), rtmidi.MidiOut().get_ports()
    except Exception:
        return [], []


class UsbMidiTransport(_Transport):
    def __init__(self, port_name: str):
        import rtmidi
        self.out = rtmidi.MidiOut()
        self.inp = rtmidi.MidiIn()
        outs, ins = self.out.get_ports(), self.inp.get_ports()
        oi = next((i for i, n in enumerate(outs) if n == port_name), None)
        if oi is None:
            raise ConnectionError(f"MIDI port {port_name!r} not found.")
        self.out.open_port(oi)
        base = port_name.rsplit(" ", 1)[0]
        ii = next((i for i, n in enumerate(ins) if n == port_name or n.rsplit(" ", 1)[0] == base), None)
        self._q: queue.Queue = queue.Queue()
        if ii is not None:
            self.inp.open_port(ii)
            self.inp.set_callback(lambda msg, _d: self._q.put(bytes(msg[0])))
        self.name = port_name

    def send(self, data: bytes):
        # rtmidi wants one message at a time
        i = 0
        while i < len(data):
            n = 2 if (data[i] & 0xF0) in (0xC0, 0xD0) else 3
            self.out.send_message(list(data[i:i + n]))
            i += n

    def recv(self, timeout: float) -> bytes:
        try:
            return self._q.get(timeout=timeout)
        except queue.Empty:
            return b""

    def close(self):
        for p in (self.out, self.inp):
            try:
                p.close_port()
            except Exception:
                pass


class CQConnection:
    """Talks to the mixer from background threads.

    * set(param, value) queues a change; fast fader moves are merged and sent
      about 40 times a second, so the network never floods.
    * Updates from the mixer (someone moving a fader on the desk, or answers
      to get requests) call on_update(param, value) from a background thread.
    * While connected, the values in sync_params are read again in small
      batches, about 320 a second, a full round in about a second, so changes made on the desk show up even if
      the desk doesn't announce them. Answers about a value this app changed in
      the last HOLD seconds are ignored, so an old answer can't pull a fader back.
    """

    HOLD = 0.6          # seconds to ignore the desk's answers after we change a value
    SYNC_EVERY = 2      # send-loop ticks (25 ms each) between background read batches
    BATCH = 16          # get requests per batch

    def __init__(self):
        self.transport: _Transport | None = None
        self.values: dict[int, int] = {}
        self.on_update = None          # callback(param, value)
        self.on_status = None          # callback(connected: bool, message: str)
        self._pending: dict[int, int] = {}
        self._raw: list[bytes] = []
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads: list[threading.Thread] = []
        self.connected = False
        self._recent: dict[int, float] = {}   # param -> when we last changed it
        self.sync_params: list[int] = []
        self._sync_pos = 0

    # ---- lifecycle
    def connect_tcp(self, host: str, port: int = TCP_PORT):
        self._start(lambda: TcpTransport(host, port))

    def connect_midi(self, port_name: str):
        self._start(lambda: UsbMidiTransport(port_name))

    def _start(self, factory):
        self.disconnect()
        self._stop = threading.Event()
        t = threading.Thread(target=self._run, args=(factory, self._stop), daemon=True, name="CQConnection")
        self._threads = [t]
        t.start()

    def disconnect(self):
        self._stop.set()
        tr = self.transport
        if tr is not None:
            tr.close()
        for t in self._threads:
            t.join(timeout=2)
        self._threads = []
        self.transport = None
        if self.connected:
            self.connected = False
            self._status(False, "Disconnected")

    def _status(self, ok, msg):
        if self.on_status:
            self.on_status(ok, msg)

    def _run(self, factory, stop: threading.Event):
        try:
            tr = factory()
        except Exception as exc:
            self._status(False, f"Could not connect: {exc}")
            return
        self.transport = tr
        self.connected = True
        self._status(True, f"Connected to {tr.name}")
        parser = NrpnParser()
        sender = threading.Thread(target=self._send_loop, args=(tr, stop), daemon=True, name="CQSender")
        sender.start()
        try:
            while not stop.is_set():
                data = tr.recv(0.2)
                if data:
                    for param, value in parser.feed(data):
                        t = self._recent.get(param)
                        if t is not None and time.monotonic() - t < self.HOLD:
                            continue        # an answer from before our own change
                        self.values[param] = value
                        if self.on_update:
                            self.on_update(param, value)
        except Exception as exc:
            if not stop.is_set():
                self._status(False, f"Connection lost: {exc}")
        finally:
            stop.set()
            sender.join(timeout=1)
            tr.close()
            if self.transport is tr:
                self.transport = None
            if self.connected:
                self.connected = False

    def _sync_batch(self) -> bytes:
        """The next few values to read again in the background (empty if none)."""
        ps = self.sync_params
        if not ps:
            return b""
        if self._sync_pos >= len(ps):
            self._sync_pos = 0
        part = ps[self._sync_pos:self._sync_pos + self.BATCH]
        self._sync_pos += self.BATCH
        return b"".join(get_bytes(p) for p in part)

    def _send_loop(self, tr, stop):
        tick = 0
        while not stop.is_set():
            tick += 1
            with self._lock:
                pending, self._pending = self._pending, {}
                raw, self._raw = self._raw[:1], self._raw[1:]   # one batch of raw messages per tick
            if not raw and tick % self.SYNC_EVERY == 0:
                batch = self._sync_batch()
                if batch:
                    raw = [batch]
            try:
                for chunk in raw:
                    tr.send(chunk)
                if pending:
                    tr.send(b"".join(nrpn_bytes(p, v) for p, v in pending.items()))
            except Exception as exc:
                if not stop.is_set():
                    self._status(False, f"Connection lost: {exc}")
                stop.set()
                tr.close()
                return
            time.sleep(0.025)

    # ---- commands
    def set(self, param: int, value: int):
        self.values[param] = value
        self._recent[param] = time.monotonic()
        with self._lock:
            self._pending[param] = value

    def send_raw(self, data: bytes):
        with self._lock:
            self._raw.append(data)

    def request(self, params):
        """Ask the mixer for current values (answers arrive through on_update)."""
        data = b"".join(get_bytes(p) for p in params)
        # send in small batches so the desk isn't swamped
        step = 9 * 16
        for i in range(0, len(data), step):
            self.send_raw(data[i:i + step])

    def recall_scene(self, scene: int):
        self.send_raw(scene_bytes(scene))
