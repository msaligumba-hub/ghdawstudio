import copy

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
    def heard(t):                                # after effects, then the fader
        levels = automix._measure(s, t)
        on = automix._sounding(levels)
        return automix._rms_db(automix._measure(s, t, t.fx)[on]) + t.volume_db

    assert abs(heard(lead) - -28) < 0.5 and abs(heard(backup) - -37) < 0.5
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


def test_undo_survives_a_rename(tmp_path):
    s = make(tmp_path, [("Main 1", 0.02)])
    s.tracks[0].volume_db = -5.0
    automix.apply(s, automix.plan_mix(s, ["Lead"]))
    s.tracks[0].name = "Joy"
    assert automix.undo(s) and s.tracks[0].volume_db == -5.0


def test_stereo_pair_stays_wide_and_solo_does_not_set_the_master(tmp_path):
    s = make(tmp_path, [("Stereo 1 L", 0.1), ("Stereo 1 R", 0.1), ("Main 1", 0.5)])
    assert automix.guess_role("Stereo 1 L") == "Keys"
    roles = ["Keys", "Keys", "Lead"]
    plain = automix.plan_mix(s, roles)
    s.tracks[0].solo = True
    assert automix.plan_mix(s, roles)["master_db"] == plain["master_db"]
    assert (plain[0]["pan"], plain[1]["pan"]) == (-1.0, 1.0)


def uneven(tmp_path):
    """One voice: 40 s at normal level, then 40 s much quieter."""
    s = make(tmp_path, [("Main 1", 0.02)])
    t = s.tracks[0]
    x = np.sin(2 * np.pi * 440 * np.arange(48000 * 80) / 48000) * 0.1
    x[48000 * 40:] *= 0.3
    sf.write(s.abspath(t.file), x, 48000, subtype="PCM_24")
    t.length = len(x)
    return s


def gains(t):
    from ghstudio import edit
    return [c.gain_db for c in edit.clips(t)]


def test_sections_are_levelled_once_and_undone(tmp_path):
    s = uneven(tmp_path)
    automix.apply(s, automix.plan_mix(s, ["Lead"]))
    first = gains(s.tracks[0])
    assert first[-1] - first[0] > 6          # the quiet half came up
    automix.apply(s, automix.plan_mix(s, ["Lead"]))
    assert gains(s.tracks[0]) == first       # pressing Mix again doesn't stack
    assert automix.undo(s) and s.tracks[0].edits == []


def test_sections_can_be_left_alone_and_hand_edits_survive_undo(tmp_path):
    s = uneven(tmp_path)
    automix.apply(s, automix.plan_mix(s, ["Lead"], level_sections=False))
    assert s.tracks[0].edits == []
    from ghstudio import edit
    edit.change_gain(s.tracks[0], -3.0)
    assert automix.undo(s) and gains(s.tracks[0]) == [-3.0]


def test_lead_guitar_comes_up_only_while_nobody_sings(tmp_path):
    from ghstudio import edit
    s = make(tmp_path, [("Main 1", 0.1), ("Lead Guitar", 0.1), ("Rythm Guitar", 0.1)])
    x = np.sin(2 * np.pi * 440 * np.arange(48000 * 24) / 48000) * 0.1
    for t in s.tracks:
        y = x.copy()
        if t.name == "Main 1":
            y[48000 * 8:48000 * 16] = 0.0       # instrumental in the middle
        sf.write(s.abspath(t.file), y, 48000, subtype="PCM_24")
        t.length = len(y)

    def gain_at(mix, i, sec):
        t = copy.deepcopy(s.tracks[i])
        t.edits = mix[i]["edits"]
        return next(c.gain_db for c in edit.clips(t) if c.start <= sec * 48000 < c.end)

    roles = ["Lead", "Guitar", "Guitar"]
    mix = automix.plan_mix(s, roles, level_sections=False)
    assert gain_at(mix, 1, 12) == 4.0 and gain_at(mix, 1, 8.2) == 2.0
    assert gain_at(mix, 1, 4) == 0.0 and gain_at(mix, 1, 20) == 0.0
    assert gain_at(mix, 2, 12) == 0.0
    assert automix.plan_mix(s, roles, level_sections=False, solos=False)[1]["edits"] == []
