import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ghstudio import focusrite as fr


def test_cc_and_nrpn_bytes():
    assert fr.cc_bytes(fr.PHANTOM[0], 127) == [0xB0, 101, 127]
    assert fr.cc_bytes(fr.GAIN[1], 200) == [0xB0, 13, 127]
    assert fr.nrpn_bytes(*fr.SAFE[1], 127) == [[0xB0, 99, 1], [0xB0, 98, 32], [0xB0, 6, 127], [0xB0, 38, 0]]


def test_sender_records_and_reports_unconnected():
    m = fr.FocusriteMidi()
    assert not m.connected
    assert m.cc(fr.AIR[0], 127) is False          # nothing open: nothing sent
    assert m.sent[-1] == [0xB0, 109, 127]


def test_guess_port():
    ports = ["Microsoft GS Wavetable Synth 0", "loopMIDI Port 1"]
    assert fr.guess_port(ports) == "loopMIDI Port 1"
    assert fr.guess_port(ports, "Microsoft GS Wavetable Synth 0") == "Microsoft GS Wavetable Synth 0"
    assert fr.guess_port([]) == ""
