import os
import tempfile

import numpy as np
import soundfile as sf

from ghstudio import edit
from ghstudio.session import Session, Track

SR = 48000


def _track(tmp, n=SR, offset=1000):
    path = os.path.join(tmp, "a.wav")
    sf.write(path, np.full(n, 0.5, dtype=np.float32), SR, subtype="FLOAT")
    return Track(name="Vox", input_channel=0, file=path, offset=offset, length=n), path


def _render(t, path, pos, n):
    with sf.SoundFile(path) as h:
        x = edit.render(t, h, pos, n)
    return np.zeros(n, np.float32) if x is None else x


def test_unedited_is_one_clip_and_plays_whole_take():
    with tempfile.TemporaryDirectory() as tmp:
        t, path = _track(tmp)
        assert [(c.start, c.src, c.len) for c in edit.clips(t)] == [(1000, 0, SR)]
        x = _render(t, path, 1000, SR)
        assert abs(x[SR // 2] - 0.5) < 1e-6
        assert x[0] < 0.01                         # tiny fade so it doesn't click
        assert t.end == 1000 + SR


def test_split_delete_keep_and_end():
    with tempfile.TemporaryDirectory() as tmp:
        t, path = _track(tmp)
        assert edit.split(t, 11000)
        assert len(edit.clips(t)) == 2
        assert not edit.split(t, 500)              # outside the recording
        assert edit.delete_range(t, 11000, 21000)
        x = _render(t, path, 11000, 10000)
        assert np.all(x == 0)                      # the cut part is silent
        y = _render(t, path, 30000, 100)
        assert abs(y[50] - 0.5) < 1e-6             # later audio didn't move
        assert edit.keep_range(t, 25000, 35000)
        cl = edit.clips(t)
        assert [(c.start, c.len) for c in cl] == [(25000, 10000)]
        assert cl[0].src == 24000
        assert t.end == 35000


def test_gain_on_part_and_whole():
    with tempfile.TemporaryDirectory() as tmp:
        t, path = _track(tmp)
        assert edit.change_gain(t, 6.0, 11000, 21000)
        x = _render(t, path, 0, 40000)
        assert abs(x[16000] - 0.5 * 10 ** (6 / 20)) < 1e-4
        assert abs(x[30000] - 0.5) < 1e-6
        assert edit.change_gain(t, -6.0)           # whole recording
        x = _render(t, path, 0, 40000)
        assert abs(x[16000] - 0.5) < 1e-4
        assert abs(x[30000] - 0.5 * 10 ** (-6 / 20)) < 1e-4


def test_fades():
    with tempfile.TemporaryDirectory() as tmp:
        t, path = _track(tmp)
        assert edit.fade(t, 1000, 11000, "in")
        x = _render(t, path, 1000, 20000)
        assert x[100] < 0.01 and 0.1 < x[5000] < 0.4 and abs(x[15000] - 0.5) < 1e-6
        assert edit.fade(t, 40000, 49000, "out")
        y = _render(t, path, 30000, 20000)
        assert abs(y[5000] - 0.5) < 1e-6 and y[18990] < 0.01


def test_fade_out_in_middle_keeps_later_audio():
    with tempfile.TemporaryDirectory() as tmp:
        t, path = _track(tmp)
        assert edit.fade(t, 10000, 20000, "out")
        x = _render(t, path, 0, 40000)
        assert abs(x[5000] - 0.5) < 1e-6 and x[19990] < 0.01 and abs(x[30000] - 0.5) < 1e-6


def test_undo_snapshot_and_save_load():
    with tempfile.TemporaryDirectory() as tmp:
        s = Session(folder=tmp, samplerate=SR)
        t, path = _track(tmp)
        s.tracks.append(t)
        snap = edit.snapshot(s.tracks)
        edit.split(t, 5000)
        edit.change_gain(t, 3.0, 5000, 8000)
        s.save()
        s2 = Session.load(tmp)
        assert s2.tracks[0].edits == t.edits
        assert len(edit.clips(s2.tracks[0])) == 3
        edit.restore(snap)
        assert t.edits == [] and not edit.is_edited(t)


def test_bad_edits_are_ignored():
    with tempfile.TemporaryDirectory() as tmp:
        t, path = _track(tmp)
        t.edits = [{"start": 0, "src": SR - 10, "len": 5000}, {"oops": 1}]
        assert edit.clips(t) == []                 # clip outside the file is dropped
        assert t.end == 0
