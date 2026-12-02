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
                or not MIN_S <= dur <= MAX_S or not v.path_derivatives or ALBUM in v.albums):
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


ALBUM = "Crimson Reels"

TO_PHONE = '''on run argv
    set f to POSIX file (item 1 of argv)
    with timeout of 600 seconds
        tell application "Photos"
            if not (exists album "%s") then make new album named "%s"
            set added to import {f} into album "%s" skip check duplicates true
            set description of item 1 of added to (item 2 of argv)
            return id of item 1 of added
        end tell
    end timeout
end run''' % (ALBUM, ALBUM, ALBUM)


def send_to_phone(path, caption):
    """Manual mode: put the finished reel in the 'Crimson Reels' album (iCloud syncs it to the iPhone),
    with the caption in its Photos caption field, and copy the caption to the clipboard
    (Universal Clipboard pastes it on the phone too). Returns the new Photos item's uuid."""
    subprocess.run(["pbcopy"], input=caption, text=True, timeout=10)
    last = ""
    for _ in range(3):  # Photos sometimes answers -609 while it is still starting up
        r = subprocess.run(["osascript", "-e", TO_PHONE, str(path), caption], capture_output=True, text=True,
                           timeout=660)
        if r.returncode == 0:
            return r.stdout.strip().split("/")[0]
        last = r.stderr.strip()
        time.sleep(5)
    raise RuntimeError(f"Photos couldn't import the reel: {last[:200]}")


def cleanup(keep_days=3):
    """Delete exported originals after a few days (the finished reels in out/ are kept)."""
    cutoff = time.time() - keep_days * 86400
    for folder in store.RAW.iterdir():
        if folder.stat().st_mtime < cutoff:
            for f in folder.iterdir():
                f.unlink()
            folder.rmdir()
