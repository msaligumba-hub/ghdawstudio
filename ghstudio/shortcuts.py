"""Desktop and Start menu shortcuts for the Windows build of GH Studio.

The first time GH Studio.exe runs it adds "GH Studio" to the Desktop and the Start
menu, with the app's icon. Updates install into the same folder, so the shortcuts
keep working. "Shortcuts" on the toolbar puts them back if they were deleted.
"""
from __future__ import annotations

import os
import subprocess
import sys

NAME = "GH Studio"

_PS = r"""
$ErrorActionPreference = 'Stop'
$shell = New-Object -ComObject WScript.Shell
$made = @()
foreach ($folder in @({folders})) {{
    $dir = [Environment]::GetFolderPath($folder)
    if (-not $dir) {{ continue }}
    $link = $shell.CreateShortcut((Join-Path $dir '{name}.lnk'))
    $link.TargetPath = '{exe}'
    $link.WorkingDirectory = '{workdir}'
    $link.IconLocation = '{exe},0'
    $link.Description = 'Record and mix the CQ-18T'
    $link.Save()
    $made += $folder
}}
Write-Output ($made -join ',')
"""


def available() -> bool:
    """Shortcuts only make sense for the installed Windows app, not when running from source."""
    return sys.platform == "win32" and getattr(sys, "frozen", False)


def script(exe: str, desktop: bool = True, start_menu: bool = True) -> str:
    folders = []
    if desktop:
        folders.append("'Desktop'")
    if start_menu:
        folders.append("'Programs'")
    q = lambda s: s.replace("'", "''")
    return _PS.format(folders=", ".join(folders), name=NAME, exe=q(exe), workdir=q(os.path.dirname(exe)))


def make(desktop: bool = True, start_menu: bool = True) -> list[str]:
    """Create the shortcuts; returns the places they were made ("Desktop", "Programs")."""
    if not available():
        return []
    exe = os.path.abspath(sys.executable)
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command",
                        script(exe, desktop, start_menu)],
                       capture_output=True, text=True, timeout=30,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout or "PowerShell failed").strip()[:300])
    return [p for p in r.stdout.strip().split(",") if p]


def icon_path() -> str | None:
    """The window icon, both from source and in the PyInstaller build."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    for p in (os.path.join(base, "assets", "icon-256.png"),
              os.path.join(base, "ghstudio", "assets", "icon-256.png")):
        if os.path.exists(p):
            return p
    return None
