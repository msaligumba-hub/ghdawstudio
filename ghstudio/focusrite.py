"""Control a Focusrite Scarlett 2i2 (4th Gen) through Focusrite Control 2's MIDI control.

Focusrite Control 2 listens to one MIDI input that you pick in its Preferences
(Application > MIDI Control). GH Studio sends to that input through a virtual MIDI
cable (for example loopMIDI), so Focusrite Control 2 must be open while you use the
2i2 page. The numbers below are from Focusrite's guide "Using Focusrite Control 2
with your 2i2 4th Gen".

Focusrite Control 2 doesn't send the 2i2's settings back, so GH Studio shows what it
last sent, not what the 2i2 is set to right now.
"""
from __future__ import annotations

import threading

# Inputs tab: (CC for Analogue 1, CC for Analogue 2)
GAIN = (12, 13)            # 0-127
AUTO_GAIN = (117, 118)     # momentary: 127 starts (or cancels), 0 releases
PHANTOM = (101, 102)       # 0 off, 127 on
AIR = (109, 110)           # 0 off, 127 on
INST = (126, 127)          # each press steps mic > line > inst
# Inputs tab NRPNs: (MSB, LSB) per input
AIR_MODE = ((0, 38), (1, 38))  # each press steps Presence > Presence & Drive
SAFE = ((0, 32), (1, 32))      # 0 off, 127 on

# Mixer tab, Mix A (the Direct Monitor mix): channel -> CC
MIX_CHANNELS = ("Input 1", "Input 2", "Playback 1", "Playback 2")
MIX_LEVEL = (20, 21, 28, 29)
MIX_PAN = (30, 31, 39, 40)
MIX_MUTE = (41, 42, 49, 50)
MIX_SOLO = (51, 52, 59, 60)


def cc_bytes(cc: int, value: int, channel: int = 0) -> list[int]:
    return [0xB0 | (channel & 0x0F), cc & 0x7F, max(0, min(127, int(value)))]


def nrpn_bytes(msb: int, lsb: int, value: int, channel: int = 0) -> list[list[int]]:
    """An NRPN as the four controller messages that carry it."""
    st = 0xB0 | (channel & 0x0F)
    v = max(0, min(127, int(value)))
    return [[st, 99, msb & 0x7F], [st, 98, lsb & 0x7F], [st, 6, v], [st, 38, 0]]


def list_outputs() -> list[str]:
    try:
        import rtmidi
        return rtmidi.MidiOut().get_ports()
    except Exception:
        return []


def guess_port(ports: list[str], saved: str = "") -> str:
    """The saved port if it's still there, else a likely virtual cable."""
    if saved and saved in ports:
        return saved
    for want in ("gh studio", "focusrite", "loopmidi", "loopback", "virtual"):
        for p in ports:
            if want in p.lower():
                return p
    return ports[0] if ports else ""


class FocusriteMidi:
    """Sends MIDI to Focusrite Control 2 on channel 1."""

    def __init__(self):
        self._out = None
        self.port = ""
        self._lock = threading.Lock()
        self.sent: list[list[int]] = []     # kept for tests and the activity light

    @property
    def connected(self) -> bool:
        return self._out is not None

    def open(self, port: str) -> None:
        self.close()
        import rtmidi
        out = rtmidi.MidiOut()
        ports = out.get_ports()
        if port not in ports:
            raise RuntimeError(f"The MIDI port “{port}” isn't there any more.")
        out.open_port(ports.index(port))
        self._out = out
        self.port = port

    def close(self) -> None:
        if self._out is not None:
            try:
                self._out.close_port()
            except Exception:
                pass
        self._out = None
        self.port = ""

    def _send(self, msgs: list[list[int]]) -> bool:
        with self._lock:
            self.sent.extend(msgs)
            del self.sent[:-200]
            if self._out is None:
                return False
            try:
                for m in msgs:
                    self._out.send_message(m)
                return True
            except Exception:
                return False

    def cc(self, cc: int, value: int) -> bool:
        return self._send([cc_bytes(cc, value)])

    def nrpn(self, msb: int, lsb: int, value: int) -> bool:
        return self._send(nrpn_bytes(msb, lsb, value))
