import numpy as np
import soundfile as sf

from ghstudio import automix
from ghstudio.session import Session


def make(tmp_path, amps):
    """A session with one 4 s sine per (name, amplitude)."""
    s = Session.new(str(tmp_path), "t", 48000, len(amps))
    x = np.sin(2 * np.pi * 440 * np.arange(48000 * 4) / 48000)
    for t, (name, amp) in zip(s.tracks, amps):
        t.name, t.pan = name, 0.0
        if amp is not None:
            t.file, t.length = f"Audio/{t.input_channel}.wav", len(x)
            sf.write(s.abspath(t.file), x * amp, 48000, subtype="PCM_24")
    return s


def test_guess_role():
    got = [automix.guess_role(n) for n in (
        "Main 1", "Main 2", "Eunice", "Lead Guitar", "Guitar Rythm", "Bass", "Drums",
        "Organ", "Lapel 2", "Talkback Mic", "Main L", "Main R")]
    assert got == ["Lead", "Lead", "Backup", "Guitar", "Guitar", "Bass", "Drums",
                   "Keys", "Speech", "Mute", "Mute", "Mute"]


def test_leads_sit_above_backups_and_silence_is_muted(tmp_path):
    s = make(tmp_path, [("Main 1", 0.02), ("Eunice", 0.3), ("Lapel 1", 0.0), ("Main 2", None)])
    mix = automix.plan_mix(s, ["Lead", "Backup", "Speech", "Lead"])
    assert s.tracks[0].volume_db == 0.0          # planning changes nothing
    automix.apply(s, mix)
    lead, backup, silent, empty = s.tracks
    lead_out = 20 * np.log10(0.02 / np.sqrt(2)) + lead.volume_db
    backup_out = 20 * np.log10(0.3 / np.sqrt(2)) + backup.volume_db
    assert abs(lead_out - -28) < 0.5 and abs(backup_out - -34) < 0.5
    assert lead.pan == 0.0 and backup.pan != 0.0
    assert silent.mute and silent.volume_db == 0.0
    assert not empty.mute and empty.volume_db == 0.0
    assert lead.fx["comp"]["on"] and lead.fx["eq"]["hpf_on"]


def test_limits(tmp_path):
    s = make(tmp_path, [("Main 1", 0.004), ("Drums", 0.99)])
    automix.apply(s, automix.plan_mix(s, ["Lead", "Drums"]))
    assert all(-60 <= t.volume_db <= 12 for t in s.tracks)
    assert -30 <= s.master_db <= 6


def test_undo_returns_to_before_the_first_mix(tmp_path):
    s = make(tmp_path, [("Main 1", 0.02), ("Eunice", 0.3)])
    s.tracks[0].volume_db, s.master_db = -5.0, -3.0
    s.tracks[0].fx = {"plugins": [{"path": "x.vst3", "name": "X", "on": False, "state": ""}]}
    automix.apply(s, automix.plan_mix(s, ["Lead", "Backup"]))
    assert s.tracks[0].fx["plugins"][0]["path"] == "x.vst3"
    automix.apply(s, automix.plan_mix(s, ["Backup", "Lead"]))
    assert automix.can_undo(s) and automix.undo(s)
    assert (s.tracks[0].volume_db, s.tracks[0].pan, s.master_db) == (-5.0, 0.0, -3.0)
    assert "comp" not in s.tracks[0].fx
    assert not automix.can_undo(s)


def test_nothing_recorded(tmp_path):
    s = make(tmp_path, [("Main 1", None)])
    assert automix.plan_mix(s, ["Lead"]) == {}
