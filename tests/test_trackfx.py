import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import numpy as np
import pytest
from ghstudio import trackfx
from ghstudio.session import Session, Track


def test_settings_fill_defaults_and_fix_bad_values():
    t = Track(name="Vox", input_channel=0)
    fx = trackfx.settings(t)
    assert fx["eq"]["hpf"] == 80.0 and fx["plugins"] == []
    assert not trackfx.is_active(t)
    t.fx = {"eq": {"on": True, "mid_gain": 3}, "plugins": [{"name": "no path"}, {"path": "C:/x.vst3"}], "junk": 1}
    fx = trackfx.settings(t)
    assert fx["eq"]["on"] and fx["eq"]["mid_gain"] == 3.0
    assert [p["path"] for p in fx["plugins"]] == ["C:/x.vst3"]
    assert trackfx.is_active(t)
    assert "EQ" in trackfx.summary(t)


@pytest.mark.skipif(not trackfx.AVAILABLE, reason="pedalboard not installed")
def test_chain_processes_and_follows_changes():
    t = Track(name="Kick", input_channel=0)
    ch = trackfx.TrackChain(t, 48000)
    ch.sync()
    assert not ch.active
    x = (np.random.default_rng(1).standard_normal(4096) * 0.1).astype(np.float32)
    t.fx = {"eq": {"on": True, "low_gain": 6.0}, "comp": {"on": True}, "reverb": {"on": True, "mix": 0.5}}
    trackfx.changed(t)
    ch.sync()
    assert ch.active
    y = ch.process(x)
    assert y.shape == x.shape and np.all(np.isfinite(y)) and not np.allclose(x, y)
    # only a parameter changed: same chain, new value
    t.fx["eq"]["low_gain"] = -6.0
    trackfx.changed(t)
    ch.sync()
    y2 = ch.process(x)
    assert np.all(np.isfinite(y2))


def test_add_track_keeps_input_order(tmp_path):
    s = Session.new(str(tmp_path / "s"), "S", 48000, 4)
    s.remove_track(s.tracks[1])
    assert [t.input_channel for t in s.tracks] == [0, 2, 3]
    t = s.add_track(1, "Bass")
    assert [x.input_channel for x in s.tracks] == [0, 1, 2, 3] and t.name == "Bass"
    s.add_track(9)
    assert s.tracks[-1].input_channel == 9
    s.tracks[1].fx = {"eq": {"on": True}}
    s.save()
    s2 = Session.load(str(tmp_path / "s"))
    assert s2.tracks[1].fx["eq"]["on"] is True
