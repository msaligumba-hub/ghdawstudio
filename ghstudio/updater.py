"""Check GitHub for a newer GH Studio and install it.

Releases live at https://github.com/msaligumba-hub/ghdawstudio/releases. A
release is a tag like "v0.3.0" with the Windows build attached as
GH-Studio-Windows.zip (made by .github/workflows/build.yml).

Installing: the zip is downloaded to a temp folder, then a small PowerShell
script waits for GH Studio to close, copies the new files over the program
folder and starts GH Studio again. When running from source (not the .exe),
the release page is opened instead.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import urllib.error
import urllib.request

from . import __version__

REPO = "msaligumba-hub/ghdawstudio"
API_RELEASES = f"https://api.github.com/repos/{REPO}/releases?per_page=20"
RELEASES_PAGE = f"https://github.com/{REPO}/releases"
ASSET_NAME = "GH-Studio-Windows.zip"
USER_AGENT = f"GH-Studio/{__version__}"


def parse_version(text: str) -> tuple[int, ...]:
    """'v1.2.3' / '1.2' -> (1, 2, 3) / (1, 2, 0). Unknown text -> (0,)."""
    m = re.search(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", text or "")
    if not m:
        return (0,)
    return tuple(int(g or 0) for g in m.groups())


def is_newer(remote: str, local: str = __version__) -> bool:
    return parse_version(remote) > parse_version(local)


class Release:
    def __init__(self, data: dict):
        self.tag = data.get("tag_name", "")
        self.version = self.tag.lstrip("vV")
        self.name = data.get("name") or self.tag
        self.notes = (data.get("body") or "").strip()
        self.page = data.get("html_url") or RELEASES_PAGE
        self.asset_url = None
        self.asset_size = 0
        for a in data.get("assets", []):
            if a.get("name") == ASSET_NAME:
                self.asset_url = a.get("browser_download_url")
                self.asset_size = a.get("size", 0)


def fetch_latest(timeout: float = 10.0) -> Release | None:
    """The newest published release that has the Windows zip attached, or None.

    Releases whose build hasn't attached the zip (still building, or failed) are skipped,
    so nobody is offered an update with nothing to download."""
    req = urllib.request.Request(API_RELEASES, headers={"User-Agent": USER_AGENT,
                                                        "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.load(r)
    except urllib.error.HTTPError as e:
        if e.code == 404:          # no releases yet
            return None
        if e.code in (403, 429):   # GitHub allows 60 of these an hour per internet connection
            return latest_from_page(timeout)
        raise
    return pick_release(data)


def latest_from_page(timeout: float = 10.0) -> Release | None:
    """The same answer from the ordinary release page, which that limit doesn't cover.
    No release notes this way."""
    def open_url(url, method="GET"):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT}, method=method)
        return urllib.request.urlopen(req, timeout=timeout)

    with open_url(RELEASES_PAGE + "/latest", "HEAD") as r:     # redirects to .../releases/tag/vX.Y.Z
        page = r.geturl()
    tag = page.partition("/releases/tag/")[2]
    if not tag:
        return None
    asset = f"{RELEASES_PAGE}/download/{tag}/{ASSET_NAME}"
    try:
        with open_url(asset, "HEAD"):
            pass
    except urllib.error.HTTPError as e:
        if e.code == 404:          # no zip attached
            return None
        raise
    return Release({"tag_name": tag, "html_url": page,
                    "assets": [{"name": ASSET_NAME, "browser_download_url": asset}]})


def pick_release(data) -> Release | None:
    best = None
    for d in data if isinstance(data, list) else []:
        if d.get("draft") or d.get("prerelease"):
            continue
        rel = Release(d)
        if not rel.asset_url:
            continue
        try:
            parse_version(rel.version)
        except Exception:
            continue
        if best is None or parse_version(rel.version) > parse_version(best.version):
            best = rel
    return best


def check_async(callback):
    """callback(release_or_None, error_or_None) is called from a background thread."""
    def run():
        try:
            callback(fetch_latest(), None)
        except Exception as exc:          # offline, GitHub down, etc.
            callback(None, exc)
    threading.Thread(target=run, daemon=True, name="UpdateCheck").start()


def can_self_install() -> bool:
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def install_dir() -> str:
    return os.path.dirname(os.path.abspath(sys.executable))


def download(release: Release, progress=None, cancel=None) -> str:
    """Download the release zip; returns its path."""
    folder = tempfile.mkdtemp(prefix="ghstudio-update-")
    path = os.path.join(folder, ASSET_NAME)
    req = urllib.request.Request(release.asset_url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r, open(path, "wb") as f:
        total = int(r.headers.get("Content-Length") or release.asset_size or 0)
        done = 0
        while True:
            if cancel and cancel():
                raise InterruptedError("cancelled")
            chunk = r.read(256 * 1024)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress:
                progress(done, total)
    return path


_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
$pidToWait = {pid}
$zip = '{zip}'
$dest = '{dest}'
$exe = Join-Path $dest 'GH Studio.exe'
$log = Join-Path (Split-Path $zip) 'update.log'
try {{
  try {{ Wait-Process -Id $pidToWait -Timeout 120 }} catch {{ }}
  Start-Sleep -Seconds 1
  $tmp = Join-Path (Split-Path $zip) 'unpacked'
  Expand-Archive -LiteralPath $zip -DestinationPath $tmp -Force
  $src = $tmp
  $inner = Get-ChildItem -LiteralPath $tmp -Directory
  if (($inner | Measure-Object).Count -eq 1 -and -not (Get-ChildItem -LiteralPath $tmp -File)) {{ $src = $inner[0].FullName }}
  Copy-Item -Path (Join-Path $src '*') -Destination $dest -Recurse -Force
  Start-Process -FilePath $exe
}} catch {{
  $_ | Out-File -FilePath $log
  Add-Type -AssemblyName PresentationFramework
  [System.Windows.MessageBox]::Show("GH Studio couldn't install the update: $($_.Exception.Message)`n`nDetails: $log", 'GH Studio update') | Out-Null
  if (Test-Path $exe) {{ Start-Process -FilePath $exe }}
}}
"""


def start_install(zip_path: str):
    """Start the installer script. The caller must quit GH Studio right after."""
    dest = install_dir()
    if not os.access(dest, os.W_OK):
        raise PermissionError(f"GH Studio's folder can't be written to: {dest}. "
                              "Move the GH Studio folder somewhere like Documents and try again.")
    script = _SCRIPT.format(pid=os.getpid(), zip=zip_path.replace("'", "''"), dest=dest.replace("'", "''"))
    ps1 = os.path.join(os.path.dirname(zip_path), "install-update.ps1")
    with open(ps1, "w", encoding="utf-8-sig") as f:
        f.write(script)
    flags = 0x08000000  # CREATE_NO_WINDOW
    subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", ps1],
                     creationflags=flags, close_fds=True)
