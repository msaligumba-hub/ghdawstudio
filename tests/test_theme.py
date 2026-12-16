from ghstudio.mixer import strip_badge
from ghstudio import theme


def test_strip_badges():
    assert strip_badge("ip7") == "7"
    assert strip_badge("m-mainlr") == "LR"
    assert strip_badge("m-out3") == "OUT3"
    assert strip_badge("m-fx2") == "FX2"
    assert strip_badge("dca1") == "DCA1"
    assert strip_badge("usb") == "USB"


def test_colour_helpers():
    assert theme.mix("#000000", "#ffffff", 0.5) in ("#808080", "#7f7f7f")
    assert theme.readable_on("#e6edf3") == "#0e1116"
    assert theme.readable_on("#1f6feb") == "#ffffff"
