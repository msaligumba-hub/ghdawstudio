from ghstudio import remote
from ghstudio import cqcontrol as cq


def test_pin_and_tokens():
    a = remote._Auth("123456")
    tok, err = a.login("192.168.1.5", "000000")
    assert tok is None and err
    tok, err = a.login("192.168.1.5", "123456")
    assert tok and not err
    assert a.check(tok)
    assert not a.check("nope") and not a.check(None)
    a.logout(tok)
    assert not a.check(tok)


def test_new_pin_signs_everyone_out():
    a = remote._Auth("123456")
    tok, _ = a.login("10.0.0.2", "123456")
    a.set_pin("654321")
    assert not a.check(tok)
    assert a.login("10.0.0.2", "123456")[0] is None
    assert a.login("10.0.0.2", "654321")[0]


def test_wrong_pins_lock_one_phone_then_everyone():
    a = remote._Auth("123456")
    for _ in range(remote.IP_FAILS):
        a.login("10.0.0.9", "111111")
    assert a.login("10.0.0.9", "123456")[0] is None          # this phone waits
    assert a.login("10.0.0.10", "123456")[0]                  # others still can
    b = remote._Auth("123456")
    for i in range(remote.ALL_FAILS):
        b.login(f"10.0.1.{i}", "111111")
    assert b.login("10.0.2.1", "123456")[0] is None          # too many from everywhere


def test_pin_shape():
    a = remote._Auth("123456")
    for bad in (123456, "12345", "1234567", "abcdef", None, ["123456"]):
        assert a.login("10.0.0.3", bad)[0] is None
    p = remote.new_pin()
    assert len(p) == 6 and p.isdigit()


def test_only_local_addresses_and_hosts():
    assert remote._local_client("192.168.1.20")
    assert remote._local_client("10.1.2.3")
    assert remote._local_client("127.0.0.1")
    assert remote._local_client("100.70.1.1")
    assert not remote._local_client("8.8.8.8")
    assert remote._host_ok("192.168.1.20:8080")
    assert remote._host_ok("localhost:8080")
    assert remote._host_ok("[fe80::1]:8080")
    assert not remote._host_ok("evil.example.com")
    assert not remote._host_ok("evil.example.com:8080")
    assert not remote._host_ok("")


def test_params():
    P = remote.RemoteServer._param
    src = {s.key: s for s in cq.SOURCES}
    assert P("ip3", "Out 2", False) == cq.level_param(src["ip3"], "Out 2")
    assert P("st1", "Main LR", True) == cq.mute_param(src["st1"])
    assert P("master", "Out 4", False) == cq.master_level_param("Out 4")
    assert P("master", "FX 1", True) is None                  # FX send masters have no mute
    assert P("fx1", "FX 2", False) is None                    # FX returns can't feed FX sends
    assert P("ip99", "Main LR", False) is None
    assert P(3, "Main LR", False) is None
