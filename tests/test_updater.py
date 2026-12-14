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
