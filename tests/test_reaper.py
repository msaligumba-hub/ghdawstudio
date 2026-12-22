import numpy as np
import soundfile as sf

from ghstudio import edit, reaper
from ghstudio.session import Session

RPP = '''<REAPER_PROJECT 0.1 "7.0" 1
  MASTER_VOLUME 0.5 0 -1 -1 1
  <TRACK {A}
    NAME "Lead Vocal"
    VOLPAN 2 -0.5 -1 -1 1
    MUTESOLO 0 0 0
    <ITEM
      POSITION 1
      LENGTH 2
      SOFFS 0.5
      FADEIN 1 0.01 0 1 0 0 0
      VOLPAN 0.5 0 1 -1
      <SOURCE WAVE
        FILE "Media\\01-take-261213_0937.wav"
      >
    >
  >
  <TRACK {B}
    NAME ""
    VOLPAN 0 0 -1 -1 1
    MUTESOLO 1 0 0
    <ITEM
      POSITION 0
      LENGTH 4
      SOFFS 0
      <SOURCE WAVE
        FILE "Media\\02-Bass-261213_0937.wav"
      >
    >
  >
>
'''


def project(tmp_path):
    (tmp_path / "Media").mkdir()
    for n in ("01-take", "02-Bass"):
        sf.write(tmp_path / "Media" / f"{n}-261213_0937.wav", np.zeros(48000 * 4), 48000, subtype="PCM_24")
    (tmp_path / "Sunday.rpp").write_text(RPP, encoding="utf-8")
    return str(tmp_path / "Sunday.rpp")


def test_import(tmp_path):
    session, notes = reaper.import_project(project(tmp_path), str(tmp_path / "out"))
    s = Session.load(session.folder)
    lead, bass = s.tracks
    assert (s.name, s.samplerate, s.master_db) == ("Sunday", 48000, -6.02)
    assert (lead.name, lead.volume_db, lead.pan, lead.mute, lead.armed) == ("Lead Vocal", 6.02, -0.5, False, False)
    c = edit.clips(lead)[0]
    assert (c.start, c.src, c.len, c.gain_db, c.fade_in) == (48000, 24000, 96000, -6.02, 480)
    assert (bass.name, bass.volume_db, bass.mute, bass.edits) == ("Bass", -60.0, True, [])
    assert notes == []


def test_missing_audio_is_an_error(tmp_path):
    (tmp_path / "x.rpp").write_text(RPP, encoding="utf-8")
    try:
        reaper.import_project(str(tmp_path / "x.rpp"), str(tmp_path / "out"))
    except ValueError as exc:
        assert "Media" in str(exc)
    else:
        raise AssertionError("expected an error")
