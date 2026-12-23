"""Where the clipper keeps its state.

data/clipper/ (gitignored):
  queue.json      every video it made: ready (waiting for your OK), approved, posted, sent_manual, rejected, failed
  settings.json   on/off, auto posting, how many a day, the streamer list, your channel link
  sources.json    streams already mined, and the moments used from them (never clipped twice)
  moments.json    the moment bank: good moments found this week (the long-form video is built from these)
  trends.json     what's going viral right now (scout.py)
  playbook.json   what works on OUR channel (learn.py), read by the director before every edit
  stats.json      view counts of our posted videos over time
  reports/        the weekly reviews, one Markdown file each
  youtube_token.json  the YouTube sign-in (chmod 600)
~/Library/Application Support/Crimson/clipper/ holds the media: src/ (downloads), out/ (finished), work/ (scratch).
"""
import fcntl
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from crimson import config

DATA = config.DATA_DIR / "clipper"
MEDIA = Path.home() / "Library" / "Application Support" / "Crimson" / "clipper"
SRC, OUT, WORK = MEDIA / "src", MEDIA / "out", MEDIA / "work"
REPORTS = DATA / "reports"
MANUAL_DIR = Path.home() / "Movies" / "Crimson Clips"   # manual mode: finished videos land here
LOG = config.LOG_DIR / "clipper.log"

QUEUE = DATA / "queue.json"
SETTINGS = DATA / "settings.json"
SOURCES = DATA / "sources.json"
MOMENTS = DATA / "moments.json"
TRENDS = DATA / "trends.json"
PLAYBOOK = DATA / "playbook.json"
STATS = DATA / "stats.json"
TOKEN = DATA / "youtube_token.json"
CLIENT_SECRET = DATA / "client_secret.json"   # from Google Cloud (see SETUP.md)

# Where each streamer streams. Any page yt-dlp can list works: a YouTube channel's /streams or /videos,
# kick.com/<name>/videos, twitch.tv/<name>/videos?filter=archives. Edit with `crimson clips streamer ...`.
STREAMERS = {
    "IShowSpeed": {"sources": ["https://www.youtube.com/@IShowSpeed/streams"], "search": "ishowspeed",
                   "credit": "https://www.youtube.com/@IShowSpeed", "weight": 1.0, "on": True},
    "Adin Ross": {"sources": ["https://kick.com/adinross/videos"], "search": "adin ross",
                  "credit": "https://kick.com/adinross", "weight": 1.0, "on": True},
    "N3on": {"sources": ["https://kick.com/n3on/videos", "https://www.youtube.com/@N3onLive/videos"],
             "search": "n3on", "credit": "https://kick.com/n3on", "weight": 1.0, "on": True},
    "Kai Cenat": {"sources": ["https://www.twitch.tv/kaicenat/videos?filter=archives"], "search": "kai cenat",
                  "credit": "https://www.twitch.tv/kaicenat", "weight": 1.0, "on": True},
}

DEFAULTS = {
    "enabled": True,        # the scheduler makes and posts videos
    "auto": False,          # False: each video waits for your OK. True: posts on its own.
    "shorts_per_day": 3,
    "long_per_week": 1,
    "long_day": 5,          # Saturday (Monday = 0)
    "long_hour": 15,
    "hours": None,          # Shorts posting hours; None = the playbook's best hours, else 12, 17, 21
    "min_gap_hours": 2.5,
    "channel_url": "",      # your channel, e.g. https://www.youtube.com/@yourname (used to read your stats)
    "upload": "auto", "post_on_approve": False, "post_time": "05:30", "stock": 6,       # auto: the API when signed in, else manual. manual: always hand it to you.
    "library_music": False, # royalty-free Audio Library tracks under clips (off: the owner doesn't want them)
    "streamers": STREAMERS,
}

for d in (DATA, SRC, OUT, WORK, REPORTS, config.LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)


def log(event, **info):
    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **info}, default=str)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(f"[clipper] {event} {info}", flush=True)


def read(path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write(path, obj, private=False):
    path = Path(path)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=2, default=str), encoding="utf-8")
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


@contextmanager
def locked(path=QUEUE, default=None):
    """A JSON file, locked so the server and the command line never write it at the same time."""
    with open(DATA / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        obj = read(path, [] if default is None else default)
        yield obj
        write(path, obj)


def queue():
    return read(QUEUE, [])


def settings():
    return {**DEFAULTS, **read(SETTINGS, {})}  # a saved streamer list replaces the default one


def set_setting(**changes):
    s = {**read(SETTINGS, {}), **changes}
    write(SETTINGS, s)
    log("settings", **{k: v for k, v in changes.items() if k != "streamers"})
    return settings()


def streamers(active=True):
    return {n: c for n, c in settings()["streamers"].items() if c.get("on", True) or not active}


def update(item_id, **changes):
    with locked() as q:
        for item in q:
            if item["id"] == item_id:
                item.update(changes)
                return item
    return None


def add(item):
    with locked() as q:
        q.append(item)
    return item


def first(status, kind=None):
    """The oldest item with this status (first in, first out)."""
    items = [i for i in queue() if i["status"] == status and (kind is None or i.get("kind") == kind)]
    return items[0] if items else None


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def age_days(stamp):
    try:
        return (time.time() - time.mktime(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))) / 86400
    except (TypeError, ValueError):
        return 999
