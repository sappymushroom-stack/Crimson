"""Where the Reels bot keeps its state.

data/reels/ (gitignored):
  queue.json     every reel it made: ready (waiting for your OK), approved, posted, rejected, failed
  settings.json  auto (post without asking), enabled (on/off), per_day, min_gap_hours
  insights.json  your past posts with their stats and scores
  profile.json   Claude's read of what does well on your account
  token.json     the refreshed Instagram token (chmod 600)
~/Library/Application Support/Crimson/reels/ holds the videos: raw/ (exports), out/ (finished reels), work/ (scratch).
"""
import fcntl
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from crimson import config

DATA = config.DATA_DIR / "reels"
MEDIA = Path.home() / "Library" / "Application Support" / "Crimson" / "reels"
RAW, OUT, WORK = MEDIA / "raw", MEDIA / "out", MEDIA / "work"
LOG = config.LOG_DIR / "reels.log"

QUEUE = DATA / "queue.json"
SETTINGS = DATA / "settings.json"
INSIGHTS = DATA / "insights.json"
PROFILE = DATA / "profile.json"
TOKEN = DATA / "token.json"

DEFAULTS = {
    "enabled": True,      # the scheduler makes and posts reels
    "auto": False,        # False: each reel waits for your OK. True: posts on its own.
    "per_day": 3,         # posts a day (you asked for 2-3)
    "min_gap_hours": 2.5, # never two posts closer than this
    "hours": None,        # posting hours; None = learned from your best posts
}

for d in (DATA, RAW, OUT, WORK, config.LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)


def log(event, **info):
    line = json.dumps({"at": time.strftime("%Y-%m-%dT%H:%M:%S"), "event": event, **info}, default=str)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(f"[reels] {event} {info}", flush=True)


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
def locked():
    """The queue, locked so the server and the command line never write it at the same time."""
    with open(DATA / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        q = read(QUEUE, [])
        yield q
        write(QUEUE, q)


def queue():
    return read(QUEUE, [])


def settings():
    return {**DEFAULTS, **read(SETTINGS, {})}


def set_setting(**changes):
    s = {**read(SETTINGS, {}), **changes}
    write(SETTINGS, s)
    log("settings", **changes)
    return {**DEFAULTS, **s}


def used_uuids():
    """Photos videos already made into a reel (posted, waiting, or turned down): never offered again."""
    q = queue()
    # photos_uuid: the finished reel itself, once manual mode put it in the Photos library
    return {item["uuid"] for item in q if item.get("uuid")} | {i["photos_uuid"] for i in q if i.get("photos_uuid")}


def update(item_id, **changes):
    with locked() as q:
        for item in q:
            if item["id"] == item_id:
                item.update(changes)
                return item
    return None


def newest(status):
    items = [i for i in queue() if i["status"] == status]
    return items[-1] if items else None
