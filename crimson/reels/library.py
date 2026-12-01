"""The camera roll: finds videos in the Photos library and exports the ones the bot picked.

Reading the library needs Full Disk Access (the Crimson server has it). Most videos live only in iCloud,
so export goes through the Photos app, which downloads the video first (macOS asks once to allow it).
Whole camera roll is allowed (your choice); screen recordings, hidden, shared-with-you and already-used videos are skipped.
"""
import random
import subprocess
import time

from . import store

MIN_S, MAX_S = 4, 300


def candidates(n=16, recent_days=365):
    import osxphotos  # slow to import; only needed here

    db = osxphotos.PhotosDB()
    used = store.used_uuids()
    now = time.time()
    pool = []
    for v in db.photos(images=False, movies=True):
        dur = (v.exif_info.duration if v.exif_info else 0) or 0
        if (v.uuid in used or v.hidden or v.screen_recording or getattr(v, "shared", False)
                or not MIN_S <= dur <= MAX_S or not v.path_derivatives):
            continue
        age_days = (now - v.date.timestamp()) / 86400
        if age_days > recent_days:
            continue
        pool.append({
            "uuid": v.uuid, "date": v.date.isoformat(), "duration": dur, "favorite": v.favorite,
            "orientation": "vertical" if (v.height or 0) > (v.width or 0) else "horizontal",
            "place": (v.place.name.split(",")[0] if v.place and v.place.name else ""),
            "thumb": v.path_derivatives[0], "age_days": age_days,
        })
    # Favorites and recent videos first, plus a few older ones for variety.
    pool.sort(key=lambda c: (not c["favorite"], c["age_days"]))
    head = pool[: n * 3 // 4]
    rest = pool[n * 3 // 4:]
    return head + random.sample(rest, min(len(rest), n - len(head)))


def export(uuid):
    """Have Photos export the video (current edit, downloading from iCloud if needed). Returns its path."""
    folder = store.RAW / uuid
    folder.mkdir(parents=True, exist_ok=True)
    for f in folder.iterdir():
        return f
    script = f'''with timeout of 900 seconds
        tell application "Photos" to export {{media item id "{uuid}/L0/001"}} to (POSIX file "{folder}" as alias)
    end timeout'''
    last = ""
    for _ in range(3):  # Photos sometimes answers -609 while it is still starting up
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=960)
        files = list(folder.iterdir())
        if files:
            return files[0]
        last = r.stderr.strip()
        time.sleep(5)
    raise RuntimeError(f"Photos couldn't export the video: {last[:200]}")


def cleanup(keep_days=3):
    """Delete exported originals after a few days (the finished reels in out/ are kept)."""
    cutoff = time.time() - keep_days * 86400
    for folder in store.RAW.iterdir():
        if folder.stat().st_mtime < cutoff:
            for f in folder.iterdir():
                f.unlink()
            folder.rmdir()
