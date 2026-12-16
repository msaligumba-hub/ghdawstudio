"""CQ control protocol tests against a fake mixer on localhost."""
import os, socket, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ghstudio import cqcontrol as cq


def src(key):
    return next(s for s in cq.SOURCES if s.key == key)


def test_addresses_match_protocol_examples():
    # values checked against Allen & Heath's CQ MIDI Protocol V1.2 tables
    assert cq.split(cq.level_param(src("ip1"), "Main LR")) == (0x40, 0x00)
    assert cq.split(cq.level_param(src("ip1"), "Out 1")) == (0x40, 0x44)
    assert cq.split(cq.level_param(src("ip1"), "Out 6")) == (0x40, 0x49)
    assert cq.split(cq.level_param(src("ip2"), "Out 1")) == (0x40, 0x50)
    assert cq.split(cq.level_param(src("ip6"), "Out 1")) == (0x41, 0x00)
    assert cq.split(cq.level_param(src("ip16"), "Out 1")) == (0x41, 0x78)
    assert cq.split(cq.level_param(src("st1"), "Out 1")) == (0x42, 0x64)
    assert cq.split(cq.level_param(src("st2"), "Out 1")) == (0x42, 0x7C)
    assert cq.split(cq.level_param(src("usb"), "Out 1")) == (0x43, 0x14)
    assert cq.split(cq.level_param(src("bt"), "Out 1")) == (0x43, 0x2C)
    assert cq.split(cq.level_param(src("fx1"), "Out 1")) == (0x46, 0x14)
    assert cq.split(cq.level_param(src("fx1"), "Main LR")) == (0x40, 0x3C)
    assert cq.split(cq.level_param(src("fx4"), "Main LR")) == (0x40, 0x3F)
    assert cq.split(cq.level_param(src("ip1"), "FX 1")) == (0x4C, 0x14)
    assert cq.split(cq.level_param(src("ip1"), "FX 4")) == (0x4C, 0x17)
    assert cq.split(cq.level_param(src("ip16"), "FX 1")) == (0x4C, 0x50)
    assert cq.split(cq.level_param(src("st1"), "FX 1")) == (0x4C, 0x74)
    assert cq.split(cq.level_param(src("usb"), "FX 1")) == (0x4D, 0x04)
    assert cq.split(cq.level_param(src("bt"), "FX 1")) == (0x4D, 0x0C)
    assert cq.split(cq.pan_param(src("ip16"))) == (0x50, 0x0F)
    assert cq.split(cq.pan_param(src("st1"))) == (0x50, 0x18)
    assert cq.split(cq.pan_param(src("fx1"))) == (0x50, 0x3C)
    assert cq.split(cq.mute_param(src("ip1"))) == (0x00, 0x00)
    assert cq.split(cq.mute_param(src("usb"))) == (0x00, 0x1C)
    assert cq.split(cq.mute_param(src("fx1"))) == (0x00, 0x51)
    assert cq.split(cq.master_mute_param("Main LR")) == (0x00, 0x44)
    assert cq.split(cq.master_mute_param("Out 6")) == (0x00, 0x4A)
    assert cq.split(cq.master_level_param("Main LR")) == (0x4F, 0x00)
    assert cq.split(cq.master_level_param("Out 1")) == (0x4F, 0x01)
    assert cq.split(cq.master_level_param("FX 1")) == (0x4F, 0x0D)
    assert cq.split(cq.master_level_param("FX 4")) == (0x4F, 0x10)
    assert cq.split(cq.dca_level_param(1)) == (0x4F, 0x20)
    assert cq.split(cq.dca_mute_param(4)) == (0x02, 0x03)
    assert cq.split(cq.mute_group_param(1)) == (0x04, 0x00)


def test_message_bytes():
    # "mute Ip1 on" and "Ip1 to LR at 0 dB" examples from the protocol
    assert cq.nrpn_bytes(cq.mute_param(src("ip1")), cq.mute_value(True)).hex(" ") == "b0 63 00 b0 62 00 b0 06 00 b0 26 01"
    assert cq.nrpn_bytes(cq.level_param(src("ip1"), "Main LR"), cq.db_to_value(0)).hex(" ") == "b0 63 40 b0 62 00 b0 06 62 b0 26 00"
    assert cq.nrpn_bytes(cq.pan_param(src("ip1")), cq.pan_to_value(0)).hex(" ") == "b0 63 50 b0 62 00 b0 06 40 b0 26 00"
    assert cq.get_bytes(cq.level_param(src("ip1"), "Main LR")).hex(" ") == "b0 63 40 b0 62 00 b0 60 7f"
    assert cq.scene_bytes(1).hex(" ") == "b0 00 00 c0 00"


def test_value_encoding():
    assert cq.db_to_value(-20) == (0x2E << 7) | 0x40
    assert cq.db_to_value(10) == (0x7F << 7) | 0x40
    assert cq.db_to_value(None) == 0
    for d in (-60, -20.5, -3, 0, 4.5):
        assert abs(cq.value_to_db(cq.db_to_value(d)) - d) < 0.05
    assert cq.pan_to_value(-1) == 0 and cq.pan_to_value(1) == 16383 and cq.pan_to_value(0) == 8192
    assert abs(cq.pan_to_value(-0.5) - ((0x1F << 7) | 0x7F)) <= 2   # L50% in the protocol table


def test_parser_running_status():
    p = cq.NrpnParser()
    data = bytes([0xB0, 0x63, 0x40, 0x62, 0x00, 0x06, 0x62, 0x26, 0x00])
    assert p.feed(data[:4]) == []
    assert p.feed(data[4:]) == [(cq.addr(0x40, 0), (0x62 << 7))]


def test_tcp_roundtrip():
    server = socket.socket()
    server.bind(("127.0.0.1", 0))
    server.listen(1)
    port = server.getsockname()[1]
    got = bytearray()

    def fake_mixer():
        conn, _ = server.accept()
        # the desk reports a fader move
        conn.sendall(cq.nrpn_bytes(cq.level_param(src("ip3"), "Main LR"), cq.db_to_value(-10)))
        conn.settimeout(0.2)
        end = time.time() + 1.5
        while time.time() < end:
            try:
                d = conn.recv(4096)
            except socket.timeout:
                continue
            if not d:
                break
            got.extend(d)
            if b"\xb0\x60\x7f" in d:   # answer get requests with the mute state
                conn.sendall(cq.nrpn_bytes(cq.mute_param(src("ip1")), 1))
        conn.close()

    threading.Thread(target=fake_mixer, daemon=True).start()
    c = cq.CQConnection()
    updates, status = [], []
    c.on_update = lambda p, v: updates.append((p, v))
    c.on_status = lambda ok, m: status.append(ok)
    c.connect_tcp("127.0.0.1", port)
    time.sleep(0.3)
    assert c.connected and status[0] is True
    # many fast fader moves get merged
    for d in range(-40, 1):
        c.set(cq.level_param(src("ip1"), "Main LR"), cq.db_to_value(d))
    c.request([cq.mute_param(src("ip1"))])
    time.sleep(0.4)
    c.disconnect()
    assert (cq.level_param(src("ip3"), "Main LR"), cq.db_to_value(-10)) in updates
    assert (cq.mute_param(src("ip1")), 1) in updates
    msgs = cq.NrpnParser().feed(bytes(got))
    lv = [v for p, v in msgs if p == cq.level_param(src("ip1"), "Main LR")]
    assert lv[-1] == cq.db_to_value(0) and len(lv) < 10
    server.close()


def test_soft_keys():
    # "Soft Key #1 press 90 30 7F, release 80 30 00" from the protocol
    assert cq.soft_key_bytes(1, True).hex(" ") == "90 30 7f"
    assert cq.soft_key_bytes(1, False).hex(" ") == "80 30 00"
    assert cq.soft_key_bytes(3, True).hex(" ") == "90 32 7f"


def test_background_read_goes_round_all_params():
    c = cq.CQConnection()
    c.sync_params = list(range(40))
    seen = []
    for _ in range(4):
        b = c._sync_batch()
        seen.append(b.count(b"\xb0\x60\x7f"))
    assert seen == [16, 16, 8, 16]      # wraps round to the start


def test_no_background_read_without_params():
    assert cq.CQConnection()._sync_batch() == b""


def test_set_remembers_when_it_changed():
    c = cq.CQConnection()
    c.set(123, 456)
    assert c.values[123] == 456 and 123 in c._recent
