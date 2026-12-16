import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from ghstudio import updater


def test_versions():
    assert updater.parse_version("v0.2.0") == (0, 2, 0)
    assert updater.parse_version("1.10") == (1, 10, 0)
    assert updater.is_newer("v0.10.0", "0.9.9")
    assert not updater.is_newer("v0.2.0", "0.2.0")
    assert not updater.is_newer("garbage", "0.2.0")


def test_release_parsing():
    r = updater.Release({"tag_name": "v0.3.0", "body": "Fixes", "html_url": "https://github.com/x/y/releases/tag/v0.3.0",
                         "assets": [{"name": "other.zip", "browser_download_url": "u1"},
                                    {"name": updater.ASSET_NAME, "browser_download_url": "u2", "size": 5}]})
    assert r.version == "0.3.0" and r.asset_url == "u2" and r.asset_size == 5


def test_pick_release_skips_empty_and_drafts():
    zip_asset = {"name": updater.ASSET_NAME, "browser_download_url": "u", "size": 1}
    data = [
        {"tag_name": "v0.7.0", "draft": True, "assets": [zip_asset]},
        {"tag_name": "v0.6.1", "prerelease": True, "assets": [zip_asset]},
        {"tag_name": "v0.6.0", "assets": []},                 # build failed: no zip yet
        {"tag_name": "v0.5.0", "assets": [zip_asset]},
    ]
    r = updater.pick_release(data)
    assert r is not None and r.version == "0.5.0"
    assert updater.pick_release([]) is None
