"""Audio device access.

On Windows we load PortAudio with ASIO support (bundled with the
`sounddevice` package) so the Allen & Heath CQ ASIO driver shows up with
all of its 24 inputs and 22 outputs. A built-in "Demo" device lets the app
run without any mixer attached (for trying it out and for tests).
"""
from __future__ import annotations

import os
import sys
import threading
import time
from dataclasses import dataclass

import numpy as np

if sys.platform == "win32":
    # Must be set before sounddevice is imported.
    os.environ.setdefault("SD_ENABLE_ASIO", "1")

try:  # pragma: no cover - depends on the machine
    import sounddevice as sd
    _SD_ERROR = None
except Exception as exc:  # PortAudio missing (e.g. a Linux test box)
    sd = None
    _SD_ERROR = str(exc)

DEMO_NAME = "Demo (no mixer needed)"
DEMO_HOSTAPI = "Demo"
DEMO_INPUTS = 24
DEMO_OUTPUTS = 22


@dataclass
class DeviceInfo:
    index: int          # sounddevice index, or -1 for the demo device
    name: str
    hostapi: str
    max_inputs: int
    max_outputs: int
    default_samplerate: float

    @property
    def label(self) -> str:
        return f"{self.name}  [{self.hostapi}]  ({self.max_inputs} in / {self.max_outputs} out)"

    @property
    def is_demo(self) -> bool:
        return self.index < 0


def backend_error() -> str | None:
    return _SD_ERROR


def list_devices() -> list[DeviceInfo]:
    devices: list[DeviceInfo] = []
    if sd is not None:
        try:
            hostapis = sd.query_hostapis()
            for i, d in enumerate(sd.query_devices()):
                devices.append(DeviceInfo(
                    index=i,
                    name=d["name"],
                    hostapi=hostapis[d["hostapi"]]["name"],
                    max_inputs=int(d["max_input_channels"]),
                    max_outputs=int(d["max_output_channels"]),
                    default_samplerate=float(d["default_samplerate"]),
                ))
        except Exception:
            pass
    devices.append(DeviceInfo(-1, DEMO_NAME, DEMO_HOSTAPI, DEMO_INPUTS, DEMO_OUTPUTS, 48000.0))
    return devices


def find_cq_device(devices: list[DeviceInfo]) -> DeviceInfo | None:
    """Best guess at the CQ mixer: prefer its ASIO driver, then any device with 'CQ' in the name."""
    def score(d: DeviceInfo) -> int:
        name = d.name.lower()
        s = 0
        if "cq" in name or "allen" in name:
            s += 10
        if d.hostapi.upper() == "ASIO":
            s += 5
        if d.max_inputs >= 18:
            s += 2
        return s
    candidates = [d for d in devices if not d.is_demo and score(d) >= 10]
    return max(candidates, key=score) if candidates else None


def check_samplerate(device: DeviceInfo, samplerate: int, inputs: int, outputs: int) -> str | None:
    """Return an error message if the device can't run at this rate, else None."""
    if device.is_demo or sd is None:
        return None
    try:
        if inputs:
            sd.check_input_settings(device=device.index, channels=inputs, samplerate=samplerate, dtype="float32")
        if outputs:
            sd.check_output_settings(device=device.index, channels=outputs, samplerate=samplerate, dtype="float32")
    except Exception as exc:
        return str(exc)
    return None


class DemoStream:
    """Stands in for a sounddevice duplex stream without any hardware.

    Calls ``callback(indata, outdata, frames, time, status)`` in real time
    from a background thread. Inputs carry quiet test tones so meters and
    waveforms move; outputs go nowhere.
    """

    def __init__(self, samplerate: int, blocksize: int, channels: tuple[int, int], callback, speed: float = 1.0):
        self.samplerate = samplerate
        self.blocksize = blocksize or 1024
        self.in_ch, self.out_ch = channels
        self.callback = callback
        self.speed = speed  # >1 runs faster than real time (tests)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._pos = 0
        rng = np.random.default_rng(1)
        self._freqs = 110.0 * (2 ** (rng.integers(0, 36, self.in_ch) / 12.0))
        self.active = False

    def _make_input(self, frames: int) -> np.ndarray:
        t = (self._pos + np.arange(frames)) / self.samplerate
        out = np.empty((frames, self.in_ch), dtype=np.float32)
        for ch in range(self.in_ch):
            # each channel pulses at its own rate so the waveforms look different
            env = 0.5 + 0.5 * np.sin(2 * np.pi * t * (0.15 + 0.05 * ch))
            out[:, ch] = 0.25 * env * np.sin(2 * np.pi * self._freqs[ch] * t)
        return out

    def _run(self):
        period = self.blocksize / self.samplerate / self.speed
        next_t = time.perf_counter()
        while not self._stop.is_set():
            indata = self._make_input(self.blocksize)
            outdata = np.zeros((self.blocksize, self.out_ch), dtype=np.float32)
            try:
                self.callback(indata, outdata, self.blocksize, None, None)
            except Exception:  # keep running like a real driver would
                import traceback
                traceback.print_exc()
            self._pos += self.blocksize
            next_t += period
            delay = next_t - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            else:
                next_t = time.perf_counter()

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="DemoStream", daemon=True)
        self._thread.start()
        self.active = True

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
        self.active = False

    def close(self):
        self.stop()


def open_stream(device: DeviceInfo, out_device: DeviceInfo | None, samplerate: int,
                in_channels: int, out_channels: int, callback, blocksize: int = 0):
    """Open one duplex stream (needed for ASIO, which allows one open device).

    ``out_device`` may differ from ``device`` for non-ASIO host APIs (for
    example: record from the CQ with WASAPI and listen on laptop speakers).
    Returns an object with start/stop/close.
    """
    if device.is_demo:
        return DemoStream(samplerate, blocksize or 1024, (in_channels, out_channels), callback)
    if sd is None:
        raise RuntimeError(f"Audio system not available: {_SD_ERROR}")
    out_dev = out_device or device
    if out_dev.is_demo:
        out_dev = device
        out_channels = min(out_channels, device.max_outputs)
    if out_channels == 0:
        def cb_in(indata, frames, t, status):
            callback(indata, None, frames, t, status)
        return sd.InputStream(device=device.index, channels=in_channels, samplerate=samplerate,
                              dtype="float32", blocksize=blocksize, latency="high", callback=cb_in)
    return sd.Stream(device=(device.index, out_dev.index), channels=(in_channels, out_channels),
                     samplerate=samplerate, dtype="float32", blocksize=blocksize,
                     latency="high", callback=callback)
