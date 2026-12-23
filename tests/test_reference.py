import numpy as np
import soundfile as sf

from ghstudio import reference
from test_automix import make


def test_mix_takes_the_loudness_of_the_reference(tmp_path):
    s = make(tmp_path, [("Main 1", None)])
    rng = np.random.default_rng(1)
    t = s.tracks[0]
    t.file, t.length = "Audio/1.wav", 48000 * 20
    sf.write(s.abspath(t.file), rng.normal(0, 0.02, t.length), 48000, subtype="PCM_24")
    ref = str(tmp_path / "ref.wav")
    sf.write(ref, np.repeat(rng.normal(0, 0.1, (48000 * 20, 1)), 2, axis=1), 48000, subtype="PCM_24")
    wav, mp3 = reference.match(s, ref, str(tmp_path / "out"))
    x, _ = sf.read(wav)
    assert abs(20 * np.log10(np.sqrt(np.mean(x ** 2)) / 0.1)) < 2
    assert open(mp3, "rb").read(1) == b"\xff"
