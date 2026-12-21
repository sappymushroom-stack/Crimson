"""Where the car finder keeps its state.

data/cars/ (gitignored):
  wants.json      what you're looking for (the answers to the questions)
  settings.json   watch mode, how many listings to read per search, where you are
  seen.json       every listing read so far, with its rating (re-runs only rate new or re-priced ones)
  searches/<id>/  one folder per search: results.json, report.html, and a folder per listing (its photos)
~/Library/Application Support/Crimson/cars/chrome is the Chrome profile you sign in to Facebook with.
"""
import json
import os
import time
from datetime import datetime
from pathlib import Path

from crimson import config

DATA = config.DATA_DIR / "cars"
SEARCHES = DATA / "searches"
MEDIA = Path.home() / "Library" / "Application Support" / "Crimson" / "cars"
LOG = config.LOG_DIR / "cars.log"
WANTS, SETTINGS, SEEN = DATA / "wants.json", DATA / "settings.json", DATA / "seen.json"

DEFAULTS = {
    "per_search": 25,       # listings opened and rated per search (each one is a page load and a Claude call)
    "watch": False,         # re-run the search every watch_hours and tell you about new good ones
    "watch_hours": 6,
    "alert_at": 8,          # watch mode tells you about listings rated this or higher
    "last_run": 0,
}


def read(path, default):
    try:
        return json.loads(Path(path).read_text())
    except (OSError, ValueError):
        return default


def write(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=1))
    os.replace(tmp, path)


def settings():
    return {**DEFAULTS, **read(SETTINGS, {})}


def set_setting(**kw):
    write(SETTINGS, {**settings(), **kw})


def wants():
    return read(WANTS, {})


def log(event, **kw):
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with open(LOG, "a") as f:
        f.write(json.dumps({"at": datetime.now().isoformat(timespec="seconds"), "event": event, **kw}) + "\n")


def new_search_dir():
    d = SEARCHES / time.strftime("%Y%m%d-%H%M%S")
    d.mkdir(parents=True, exist_ok=True)
    return d


def latest_search():
    runs = sorted(p for p in SEARCHES.glob("*") if (p / "results.json").exists()) if SEARCHES.exists() else []
    return runs[-1] if runs else None
