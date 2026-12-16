from ghstudio import shortcuts


def test_script_quotes_paths_and_names_both_places():
    s = shortcuts.script(r"C:\Users\O'Neil\GH Studio\GH Studio.exe")
    assert "'Desktop', 'Programs'" in s
    assert r"C:\Users\O''Neil\GH Studio\GH Studio.exe" in s
    assert "GH Studio.lnk" in s
    assert "'Programs'" not in shortcuts.script(r"C:\x\GH Studio.exe", start_menu=False)


def test_not_available_from_source_and_icon_found():
    assert shortcuts.available() is False
    assert shortcuts.make() == []
    assert shortcuts.icon_path() and shortcuts.icon_path().endswith("icon-256.png")
