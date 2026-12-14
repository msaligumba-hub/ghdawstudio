"""Engine tests with the built-in Demo device (no hardware). Run: python -m pytest -q"""
import os
import sys
import tempfile
import time

import numpy as np
import soundfile as sf

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from ghstudio import audio_backend as ab
from ghstudio.engine import AudioEngine, STOPPED, PLAYING
from ghstudio.session import Session
from ghstudio import export


def demo():
    return [d for d in ab.list_devices() if d.is_demo][0]


def make_engine(tmp, sr=48000):
    eng = AudioEngine()
    assert eng.configure(demo(), None, sr)
    s = Session.new(os.path.join(tmp, "Test"), "Test", sr, eng.n_in)
    eng.set_session(s)
    return eng, s


def test_record_play_export():
    with tempfile.TemporaryDirectory() as tmp:
        eng, s = make_engine(tmp)
        assert len(s.tracks) == 24
        # record only the first 4 tracks
        for t in s.tracks[4:]:
            t.armed = False
        assert eng.record()
        time.sleep(1.5)
        assert eng.rec_frames > 0
        eng.stop()
        rec = [t for t in s.tracks if t.file]
        assert len(rec) == 4
        for t in rec:
            info = sf.info(s.abspath(t.file))
            assert info.samplerate == 48000 and info.channels == 1
            assert info.frames == t.length
            assert 1.2 * 48000 < t.length < 2.0 * 48000
            assert info.subtype == "PCM_24"
        # session saved and reloads
        s2 = Session.load(s.folder)
        assert [t.file for t in s2.tracks] == [t.file for t in s.tracks]

        # playback advances, meters move
        eng.seek(0)
        assert eng.play()
        time.sleep(0.6)
        assert eng.state == PLAYING
        assert eng.position > 0.3 * 48000
        _, tr, out = eng.read_meters()
        time.sleep(0.1)
        _, tr, out = eng.read_meters()
        assert tr[:4].max() > 0.01
        assert out.max() > 0.01
        eng.stop()

        # second take keeps the first on disk
        s.tracks[0].armed = True
        for t in s.tracks[1:]:
            t.armed = False
        eng.seek(0)
        old = s.tracks[0].file
        assert eng.record()
        time.sleep(0.5)
        eng.stop()
        assert s.tracks[0].file != old
        assert s.tracks[0].old_takes[0]["file"] == old
        assert os.path.exists(s.abspath(old))

        # exports
        out_dir = os.path.join(tmp, "out")
        os.makedirs(out_dir)
        files = export.export_mix(s, os.path.join(out_dir, "mix.wav"), os.path.join(out_dir, "mix.mp3"),
                                  normalize=True)
        assert len(files) == 2
        mix, sr = sf.read(files[0])
        assert mix.shape[1] == 2 and abs(len(mix) - s.length) == 0
        assert 0.85 < np.abs(mix).max() < 0.95  # normalized to -1 dBFS
        assert os.path.getsize(files[1]) > 10000
        stems = export.export_stems(s, os.path.join(out_dir, "stems"))
        assert len(stems) == 4
        for p in stems:
            assert sf.info(p).frames == s.length
        # selection export
        s.sel_start, s.sel_end = 12000, 36000
        files = export.export_mix(s, os.path.join(out_dir, "sel.wav"), start=s.sel_start, end=s.sel_end)
        assert sf.info(files[0]).frames == 24000
        eng.close_stream()


def test_mute_solo_and_loop():
    with tempfile.TemporaryDirectory() as tmp:
        eng, s = make_engine(tmp)
        for t in s.tracks[2:]:
            t.armed = False
        eng.record()
        time.sleep(1.0)
        eng.stop()
        # solo track 2 -> only it plays
        s.tracks[1].solo = True
        eng.seek(0)
        eng.play()
        time.sleep(0.3)
        eng.read_meters()
        time.sleep(0.2)
        _, tr, _ = eng.read_meters()
        assert tr[1] > 0 and tr[0] == 0
        eng.stop()
        s.tracks[1].solo = False
        # loop a short selection: playhead stays inside it
        s.sel_start, s.sel_end = 4800, 9600
        eng.loop = True
        eng.seek(0)
        eng.play()
        for _ in range(10):
            time.sleep(0.05)
            assert s.sel_start <= eng.position <= s.sel_end
        eng.stop()
        eng.loop = False
        # auto stop at end
        eng.seek(s.length - 4800)
        eng.play()
        time.sleep(1.6)
        assert eng.state == STOPPED
        eng.close_stream()


def test_peaks():
    from ghstudio.peaks import Peaks, PEAK_BLOCK
    p = Peaks()
    x = np.sin(np.linspace(0, 100, PEAK_BLOCK * 10 + 5)).astype(np.float32)
    p.add_samples(x[:3000])
    p.add_samples(x[3000:])
    p.finish()
    assert len(p) == 11
    mn, mx = p.view(0, 11, 4)
    assert len(mn) == 4 and mx.max() > 0.9 and mn.min() < -0.9
