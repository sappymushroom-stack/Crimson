"""Open (or quit) Mac apps by name. Only apps installed in the Applications folders; never runs commands."""
import difflib
import subprocess
from pathlib import Path

FOLDERS = [Path("/Applications"), Path("/System/Applications"), Path("/System/Applications/Utilities"),
           Path.home() / "Applications"]


def installed():
    apps = {}
    for folder in FOLDERS:
        if folder.is_dir():
            for p in folder.glob("*.app"):
                apps[p.stem.lower()] = p
    return apps


def find(name):
    apps = installed()
    key = name.lower().strip().removesuffix(".app")
    if key in apps:
        return apps[key]
    starts = [k for k in apps if k.startswith(key) or key in k]
    if starts:
        return apps[min(starts, key=len)]
    close = difflib.get_close_matches(key, list(apps), n=1, cutoff=0.6)
    return apps[close[0]] if close else None


def open_app(name):
    app = find(name)
    if not app:
        return f"No app called {name} is installed."
    subprocess.Popen(["open", str(app)])
    return f"Opened {app.stem}."


def quit_app(name):
    app = find(name)
    if not app:
        return f"No app called {name} is installed."
    subprocess.run(["osascript", "-e", f'tell application "{app.stem}" to quit'], capture_output=True, timeout=10)
    return f"Asked {app.stem} to quit."


TOOLS = {
    "open_app": ('open a Mac app. args: {"name": "app name, e.g. Spotify"}', open_app),
    "quit_app": ('quit a Mac app. args: {"name": "app name"}', quit_app),
}
