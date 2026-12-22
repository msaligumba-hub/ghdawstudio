"""The audio engine: one duplex stream that records the CQ's channels to disk
and plays the session back, mixed or one track per output (virtual soundcheck).

Threads:
  * audio callback  - copies input to a queue, mixes playback, updates meters
  * disk writer     - writes each armed channel to its own WAV
  * disk reader     - reads ahead from the WAV files so the callback never waits on disk
"""
from __future__ import annotations

import os
import queue
import threading
import time
import traceback

import numpy as np
import soundfile as sf

from . import audio_backend as ab
from .peaks import Peaks, peaks_path
from .session import Session, Track, db_to_gain
from . import trackfx
from . import edit
from .limiter import Limiter

STOPPED, PLAYING, RECORDING = "stopped", "playing", "recording"

CHUNK = 4096          # frames per read-ahead chunk
READ_AHEAD = 8        # chunks (~0.7 s at 48 kHz): effect changes are heard this much later


class _Chunk:
    __slots__ = ("gen", "start", "data")

    def __init__(self, gen, start, data):
        self.gen, self.start, self.data = gen, start, data


class AudioEngine:
    def __init__(self):
        self.session: Session | None = None
        self.device: ab.DeviceInfo | None = None
        self.out_device: ab.DeviceInfo | None = None
        self.samplerate = 48000
        self.n_in = 0
        self.n_out = 0
        self.mix_out = (0, 1)           # output channels for the stereo mix
        self.soundcheck = False         # True: each track to its own output channel
        self.stream = None
        self.stream_error: str | None = None
        self.last_error: str | None = None

        self.state = STOPPED
        self.position = 0               # playhead in samples
        self.loop = False
        self.follow_end_stop = True

        # meters (peak since last read)
        self.in_peaks = np.zeros(0, dtype=np.float32)
        self.track_peaks = np.zeros(0, dtype=np.float32)
        self.out_peaks = np.zeros(2, dtype=np.float32)
        self.in_clip = np.zeros(0, dtype=bool)
        self.xruns = 0

        # playback
        self._gen = 0
        self._chunks: queue.Queue = queue.Queue(maxsize=READ_AHEAD)
        self._cur: _Chunk | None = None
        self._cur_off = 0
        self._reader: threading.Thread | None = None
        self._reader_stop = threading.Event()
        self._play_tracks: list[Track] = []
        self._play_mask = np.zeros(0, dtype=np.float32)   # 0 for tracks being recorded
        self._limiter = Limiter(48000)
        self._end_at = 0

        # recording
        self._rec_queue: queue.Queue = queue.Queue()
        self._writer: threading.Thread | None = None
        self._rec_tracks: list[Track] = []
        self._rec_files: list[sf.SoundFile] = []
        self._rec_paths: list[str] = []
        self.rec_peaks: dict[int, Peaks] = {}             # id(track) -> live peaks
        self.rec_start = 0
        self.rec_frames = 0
        self.on_recording_saved = None                    # callback(session)

    # ------------------------------------------------------------------ stream
    def configure(self, device: ab.DeviceInfo, out_device: ab.DeviceInfo | None, samplerate: int,
                  mix_out=(0, 1), soundcheck=False):
        self.close_stream()
        self.device = device
        self.out_device = out_device
        self.samplerate = int(samplerate)
        self.mix_out = tuple(mix_out)
        self.soundcheck = soundcheck
        self.n_in = min(device.max_inputs, 32)
        od = out_device if (out_device and not out_device.is_demo) else device
        self.n_out = min(od.max_outputs, 32) if od else 0
        self.in_peaks = np.zeros(self.n_in, dtype=np.float32)
        self.in_clip = np.zeros(self.n_in, dtype=bool)
        return self.open_stream()

    def open_stream(self) -> bool:
        self.stream_error = None
        if self.device is None:
            self.stream_error = "No audio device chosen."
            return False
        try:
            self.stream = ab.open_stream(self.device, self.out_device, self.samplerate,
                                         self.n_in, self.n_out, self._callback)
            self.stream.start()
            return True
        except Exception as exc:
            self.stream = None
            self.stream_error = str(exc)
            return False

    def close_stream(self):
        # stop() also after an automatic stop at the end, so the disk reader
        # lets go of the WAV files (Windows can't move or delete open files)
        self.stop()
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            except Exception:
                pass
        self.stream = None

    @property
    def ready(self) -> bool:
        return self.stream is not None

    # ------------------------------------------------------------------ session
    def tracks_changed(self):
        """Tracks were added or removed (only while stopped)."""
        if self.session is not None:
            self.track_peaks = np.zeros(len(self.session.tracks), dtype=np.float32)

    def set_session(self, session: Session):
        if self.state != STOPPED:
            self.stop()
        self.session = session
        self.position = 0
        self.track_peaks = np.zeros(len(session.tracks), dtype=np.float32)

    # ------------------------------------------------------------------ transport
    def seek(self, pos: int):
        pos = max(0, int(pos))
        if self.state == RECORDING:
            return
        self.position = pos
        if self.state == PLAYING:
            self._start_reader(pos)

    def edits_changed(self):
        """Cuts, volume or fades changed: while playing, carry on with the new version."""
        if self.state == PLAYING and self.session is not None:
            self._end_at = self.session.length + self.samplerate
            self._start_reader(self.position)

    def play(self) -> bool:
        if not self.ready or self.session is None or self.state != STOPPED:
            return False
        s = self.session
        if self.loop and s.sel_end > s.sel_start and not (s.sel_start <= self.position < s.sel_end):
            self.position = s.sel_start
        self._prepare_tracks(record=False)
        self._end_at = s.length + self.samplerate  # stop 1 s after the last audio
        self._start_reader(self.position)
        self.state = PLAYING
        return True

    def record(self) -> bool:
        if not self.ready or self.session is None or self.state != STOPPED:
            return False
        s = self.session
        armed = [t for t in s.tracks if t.armed and t.input_channel < self.n_in]
        if not armed:
            self.last_error = "No tracks are armed for recording."
            return False
        os.makedirs(s.audio_folder, exist_ok=True)
        self._rec_tracks, self._rec_files, self._rec_paths = [], [], []
        self.rec_peaks = {}
        try:
            for t in armed:
                take = len(t.old_takes) + (2 if t.file else 1)
                rel = s.new_take_path(t, take)
                while os.path.exists(s.abspath(rel)):
                    take += 1
                    rel = s.new_take_path(t, take)
                f = sf.SoundFile(s.abspath(rel), "w", samplerate=self.samplerate, channels=1,
                                 subtype=s.bit_depth, format="WAV")
                self._rec_tracks.append(t)
                self._rec_files.append(f)
                self._rec_paths.append(rel)
                self.rec_peaks[id(t)] = Peaks()
        except Exception as exc:
            for f in self._rec_files:
                f.close()
            self.last_error = f"Could not create recording files: {exc}"
            return False
        self.rec_start = self.position
        self.rec_frames = 0
        self._rec_queue = queue.Queue()
        self._writer = threading.Thread(target=self._writer_loop, name="DiskWriter", daemon=True)
        self._writer.start()
        self._prepare_tracks(record=True)
        self._end_at = 1 << 62
        self._start_reader(self.position)
        self.state = RECORDING
        return True

    def stop(self):
        was = self.state
        self.state = STOPPED
        self._stop_reader()
        if was == RECORDING:
            self._rec_queue.put(None)           # tell the writer to finish
            if self._writer:
                self._writer.join()
            self._finish_recording()

    # ------------------------------------------------------------------ internals
    def _prepare_tracks(self, record: bool):
        s = self.session
        self._play_tracks = list(s.tracks)
        rec_ids = {id(t) for t in self._rec_tracks} if record else set()
        self._play_mask = np.array([0.0 if id(t) in rec_ids else 1.0 for t in self._play_tracks], dtype=np.float32)
        self.track_peaks = np.zeros(len(self._play_tracks), dtype=np.float32)

    def _start_reader(self, pos: int):
        self._stop_reader()
        self._gen += 1
        self._chunks = queue.Queue(maxsize=READ_AHEAD)
        self._cur = None
        self._reader_stop = threading.Event()
        self._reader = threading.Thread(target=self._reader_loop, args=(self._gen, pos, self._reader_stop),
                                        name="DiskReader", daemon=True)
        self._reader.start()
        # give the reader a moment to fill the first chunks so playback starts cleanly
        deadline = time.perf_counter() + 0.3
        while self._chunks.qsize() < 2 and time.perf_counter() < deadline and self._reader.is_alive():
            time.sleep(0.005)

    def _stop_reader(self):
        self._reader_stop.set()
        if self._reader is not None:
            # unblock a reader waiting on a full queue
            try:
                while True:
                    self._chunks.get_nowait()
            except queue.Empty:
                pass
            self._reader.join(timeout=2)
        self._reader = None

    def _reader_loop(self, gen: int, pos: int, stop: threading.Event):
        s = self.session
        tracks = self._play_tracks
        mask = self._play_mask
        handles: list[sf.SoundFile | None] = []
        for t, m in zip(tracks, mask):
            h = None
            if m > 0 and t.file and t.length > 0:
                try:
                    h = sf.SoundFile(s.abspath(t.file), "r")
                except Exception:
                    h = None
            handles.append(h)
        clip_lists = [edit.clips(t) for t in tracks]     # edits only change while stopped
        try:
            chains = trackfx.chains_for(tracks, self.samplerate)
        except Exception:
            traceback.print_exc()
            chains = [None] * len(tracks)
        try:
            n_tr = len(tracks)
            while not stop.is_set():
                n = CHUNK
                loop = self.loop and s.sel_end > s.sel_start and self.state != RECORDING
                if loop:
                    if pos >= s.sel_end or pos < s.sel_start:
                        pos = s.sel_start
                    n = min(n, s.sel_end - pos)
                data = np.zeros((n, n_tr), dtype=np.float32)
                for i, (t, h) in enumerate(zip(tracks, handles)):
                    if h is None:
                        continue
                    x = edit.render(t, h, pos, n, clip_lists[i])
                    if x is not None:
                        data[:, i] = x
                for i, (h, ch) in enumerate(zip(handles, chains)):
                    if h is None or ch is None:
                        continue
                    ch.sync()                          # pick up changes made in the Effects window
                    if ch.active:
                        data[:, i] = ch.process(np.ascontiguousarray(data[:, i]))
                chunk = _Chunk(gen, pos, data)
                while not stop.is_set():
                    try:
                        self._chunks.put(chunk, timeout=0.05)
                        break
                    except queue.Full:
                        continue
                pos += n
        except Exception:
            traceback.print_exc()
        finally:
            for h in handles:
                if h is not None:
                    h.close()

    def _pull(self, frames: int):
        """Return (position_after, data[frames, tracks], frames_filled) from the read-ahead, or None on underrun."""
        out = None
        start = None
        filled = 0
        while filled < frames:
            if self._cur is None or self._cur_off >= len(self._cur.data):
                try:
                    c = self._chunks.get_nowait()
                except queue.Empty:
                    break
                if c.gen != self._gen:
                    continue
                self._cur, self._cur_off = c, 0
            c = self._cur
            if out is None:
                out = np.zeros((frames, c.data.shape[1]), dtype=np.float32)
                start = c.start + self._cur_off
            take = min(frames - filled, len(c.data) - self._cur_off)
            out[filled:filled + take] = c.data[self._cur_off:self._cur_off + take]
            self._cur_off += take
            filled += take
        if out is None:
            return None
        if filled < frames:
            self.xruns += 1
        return self._cur.start + self._cur_off, out, filled

    def _mix_gains(self):
        s = self.session
        tr = self._play_tracks
        master = db_to_gain(s.master_db)
        any_solo = any(t.solo for t in tr)
        g = np.zeros(len(tr), dtype=np.float32)
        gl = np.zeros(len(tr), dtype=np.float32)
        gr = np.zeros(len(tr), dtype=np.float32)
        for i, t in enumerate(tr):
            audible = (not t.mute) and (t.solo if any_solo else True)
            if audible:
                g[i] = t.gain * self._play_mask[i]
                l, r = t.pan_gains()
                gl[i], gr[i] = g[i] * l * master, g[i] * r * master
        return g, gl, gr

    def _callback(self, indata, outdata, frames, t, status):
        if status:
            self.xruns += 1
        if indata is not None and indata.shape[1]:
            pk = np.abs(indata).max(axis=0)
            n = min(len(pk), len(self.in_peaks))
            np.maximum(self.in_peaks[:n], pk[:n], out=self.in_peaks[:n])
            self.in_clip[:n] |= pk[:n] >= 0.999
        if outdata is not None:
            outdata.fill(0)
        state = self.state
        if state == STOPPED:
            return
        if state == RECORDING and indata is not None:
            self._rec_queue.put(indata.copy())
        got = self._pull(frames)
        if got is None:
            if state == RECORDING:
                self.position += frames
            return
        pos_after, data, filled = got
        self.position = pos_after
        g, gl, gr = self._mix_gains()
        if len(self.track_peaks) == data.shape[1]:
            np.maximum(self.track_peaks, np.abs(data).max(axis=0) * g, out=self.track_peaks)
        if outdata is not None and outdata.shape[1]:
            if self.soundcheck:
                for i, tr in enumerate(self._play_tracks):
                    oc = tr.output_channel
                    if g[i] > 0 and 0 <= oc < outdata.shape[1]:
                        outdata[:, oc] += data[:, i] * g[i]
            else:
                lo, ro = self.mix_out
                if lo < outdata.shape[1]:
                    outdata[:, lo] += data @ gl
                if ro < outdata.shape[1]:
                    outdata[:, ro] += data @ gr
                both = [c for c in (lo, ro) if c < outdata.shape[1]]
                mixed = outdata[:, both]
                self._limiter.process(mixed)
                outdata[:, both] = mixed
                for k, c in enumerate((lo, ro)):
                    if c < outdata.shape[1]:
                        self.out_peaks[k] = max(self.out_peaks[k], float(np.abs(outdata[:, c]).max()))
            np.clip(outdata, -1.0, 1.0, out=outdata)
        if state == PLAYING and self.position >= self._end_at and not self.loop:
            self.state = STOPPED   # the UI notices and tidies up

    # ------------------------------------------------------------------ recording to disk
    def _writer_loop(self):
        files, tracks = self._rec_files, self._rec_tracks
        chans = [t.input_channel for t in tracks]
        peaks = [self.rec_peaks[id(t)] for t in tracks]
        try:
            while True:
                block = self._rec_queue.get()
                if block is None:
                    break
                for f, ch, p in zip(files, chans, peaks):
                    x = block[:, ch]
                    f.write(x)
                    p.add_samples(x)
                self.rec_frames += len(block)
        except Exception as exc:
            self.last_error = f"Recording to disk failed: {exc}"
            traceback.print_exc()
            # keep draining so memory doesn't grow
            while self._rec_queue.get() is not None:
                pass

    def _finish_recording(self):
        s = self.session
        for f in self._rec_files:
            try:
                f.close()
            except Exception:
                pass
        for t, rel in zip(self._rec_tracks, self._rec_paths):
            p = self.rec_peaks.get(id(t))
            if p is not None:
                p.finish()
                try:
                    p.save(peaks_path(s.abspath(rel)))
                except Exception:
                    pass
            if t.file:
                t.old_takes.append({"file": t.file, "offset": t.offset, "length": t.length,
                                    "edits": list(t.edits)})
            t.file = rel
            t.offset = self.rec_start
            t.length = self.rec_frames
            t.edits = []                 # a new take starts unedited
        self._rec_files = []
        s.samplerate = self.samplerate
        s.save()
        if self.on_recording_saved:
            self.on_recording_saved(s)

    # ------------------------------------------------------------------ meters
    def read_meters(self):
        """Return and reset (inputs, tracks, clips)."""
        a = self.in_peaks.copy()
        self.in_peaks[:] = 0
        b = self.track_peaks.copy()
        self.track_peaks[:] = 0
        c = self.out_peaks.copy()
        self.out_peaks[:] = 0
        return a, b, c
