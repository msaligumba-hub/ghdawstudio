"""Match a finished mix to a reference song: its loudness, tone and stereo width (Matchering).

No Qt here, so it can be tested alone.
"""
from __future__ import annotations

import os
import tempfile

import soundfile as sf

from . import export


def match(session, reference: str, out_base: str) -> list[str]:
    """Write `out_base`.wav and .mp3: the session's mix, matched to `reference`. Returns both."""
    import matchering as mg      # only needed here, and slow to import

    wav, mp3 = out_base + ".wav", out_base + ".mp3"
    with tempfile.TemporaryDirectory() as tmp:
        mix, ref = os.path.join(tmp, "mix.wav"), os.path.join(tmp, "ref.wav")
        data, rate = sf.read(reference, dtype="float32", always_2d=True)   # read here: no ffmpeg needed
        sf.write(ref, data, rate, subtype="PCM_24")
        export.export_mix(session, mix)
        mg.process(target=mix, reference=ref, results=[mg.pcm24(wav)],
                   config=mg.Config(max_length=4 * 60 * 60))   # a whole service, not just one song
    import lameenc
    with sf.SoundFile(wav) as h, open(mp3, "wb") as f:
        enc = lameenc.Encoder()
        enc.set_bit_rate(320)
        enc.set_in_sample_rate(h.samplerate)
        enc.set_channels(2)
        enc.set_quality(2)
        for block in h.blocks(blocksize=65536, dtype="int16", always_2d=True):
            f.write(enc.encode(block.tobytes()))
        f.write(enc.flush())
    return [wav, mp3]
