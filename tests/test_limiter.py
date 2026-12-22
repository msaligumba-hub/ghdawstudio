import numpy as np

from ghstudio.limiter import CEILING, Limiter


def test_quiet_audio_is_untouched():
    x = (np.random.default_rng(1).random((4096, 2)).astype(np.float32) - 0.5) * 0.5
    y = x.copy()
    Limiter(48000).process(y)
    assert np.array_equal(x, y)


def test_peaks_never_pass_the_ceiling_and_it_recovers():
    lim = Limiter(48000)
    t = np.arange(48000) / 48000
    x = np.stack([np.sin(2 * np.pi * 200 * t)] * 2, axis=1).astype(np.float32) * 0.3
    x[10000:12000] *= 6
    out = []
    for k in range(0, len(x), 500):
        b = x[k:k + 500].copy()
        lim.process(b)
        out.append(b)
    y = np.concatenate(out)
    assert np.abs(y).max() <= CEILING + 1e-6
    assert np.allclose(y[40000:], x[40000:], atol=0.01)
