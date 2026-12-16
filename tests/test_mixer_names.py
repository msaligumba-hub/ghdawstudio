from ghstudio.mixer import display_name, valid_color, type_color, pos_to_db, db_to_pos


def test_display_name_prefers_yours_then_track():
    assert display_name("Pastor's mic", "Kick", "Ip 1") == "Pastor's mic"
    assert display_name("  ", "Kick", "Ip 1") == "Kick"
    assert display_name("", "Input 1", "Ip 1") == "Ip 1"
    assert display_name(None, None, "Main LR") == "Main LR"


def test_colors():
    assert valid_color("#E5534B") == "#e5534b"
    assert valid_color("red") is None
    assert valid_color("") is None
    assert valid_color("#12345g") is None
    assert type_color("ip3") != type_color("fx1")
    assert type_color("dca2") != type_color("m-out1")


def test_fader_law_round_trip():
    for db in (-60, -30, -10, -5, 0, 5, 10):
        assert abs(pos_to_db(db_to_pos(db)) - db) < 0.2
    assert pos_to_db(0) is None
