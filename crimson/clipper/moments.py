"""Finding the clips in a stream, the way a human clipper skims a VOD:

1. Grab the stream's audio (smallest format) and measure loudness every second. Clip-worthy moments are
   almost always loud: yelling, laughing, a crowd. We look for spikes above the stream's normal level nearby.
2. On YouTube, add the "most replayed" heatmap: the parts viewers went back to.
3. Take the ~10 hottest windows, transcribe just those with Whisper, and hand them to Claude (director.py).
"""
import os
import random
import subprocess
import time

import numpy as np

from . import editor, scout, store, ytdl

MIN_STREAM_S = 15 * 60     # shorter videos aren't streams
MAX_AGE_DAYS = 10
WINDOWS = 10


# ---------------------------------------------------------------- which stream to mine next
def _mined():
    return store.read(store.SOURCES, {})


def mark_mined(stream_id, **info):
    with store.locked(store.SOURCES, {}) as s:
        s.setdefault(stream_id, {"mined_at": store.now(), "used": []}).update(info)


def mark_used(stream_id, start, end):
    with store.locked(store.SOURCES, {}) as s:
        s.setdefault(stream_id, {"mined_at": store.now(), "used": []})["used"].append([start, end])


def _age_ok(date):
    if not date:
        return True
    try:
        if isinstance(date, (int, float)):
            return (time.time() - date) / 86400 <= MAX_AGE_DAYS
        return (time.time() - time.mktime(time.strptime(str(date)[:8], "%Y%m%d"))) / 86400 <= MAX_AGE_DAYS
    except ValueError:
        return True


def fresh_streams(name, cfg):
    """The streamer's recent full streams we haven't mined yet, newest first."""
    mined, out = _mined(), []
    for url in cfg.get("sources", []):
        try:
            items = ytdl.listing(url, n=6)
        except RuntimeError as e:
            store.log("source_list_failed", streamer=name, url=url, error=str(e))
            continue
        for e in items:
            if e["id"] in mined or e.get("live") == "is_live" or not e["url"]:
                continue
            if not e["duration"] or e["duration"] < MIN_STREAM_S:  # 0 = live right now or unknown
                continue
            if not _age_ok(e["date"]):
                continue
            out.append({**e, "streamer": name})
    return out


def choose_streamer():
    """Weighted pick: the playbook's weights (what works for us) x this week's heat (what's hot now)."""
    pb = store.read(store.PLAYBOOK, {}).get("streamer_weights", {})
    names = list(store.streamers())
    if not names:
        raise RuntimeError("No streamers are turned on.")
    weights = [max(0.05, float(pb.get(n, store.streamers()[n].get("weight", 1.0)))) * (0.5 + scout.heat(n))
               for n in names]
    return random.choices(names, weights=weights)[0]


# ---------------------------------------------------------------- finding the hot windows
def loudness(audio, rate=4000):
    """Loudness in dB for every second of the file (streamed through ffmpeg, so a 6-hour stream is fine)."""
    p = subprocess.Popen([editor.ffmpeg(), "-hide_banner", "-loglevel", "error", "-i", str(audio), "-vn", "-ac", "1",
                          "-ar", str(rate), "-f", "s16le", "-"], stdout=subprocess.PIPE)
    out, chunk = [], rate * 2
    while True:
        buf = p.stdout.read(chunk)
        if len(buf) < chunk // 4:
            break
        x = np.frombuffer(buf[: len(buf) // 2 * 2], dtype=np.int16).astype(np.float32) / 32768
        out.append(20 * np.log10(np.sqrt(np.mean(x * x)) + 1e-6))
    p.wait()
    return np.array(out)


def _heat_curve(heatmap, n):
    curve = np.zeros(n)
    for h in heatmap:
        a, b = int(h["start_time"]), int(min(h["end_time"], n))
        curve[a:b] = h["value"]
    return curve


def hot_windows(db, heatmap=(), used=(), k=WINDOWS, before=40, after=25):
    n = len(db)
    if n < 300:
        return []
    # Excitement: how far above the surrounding 5 minutes this second is (dB), smoothed over 3 seconds.
    pad = 150
    padded = np.pad(db, pad, mode="edge")
    local = np.array([np.median(padded[i: i + 2 * pad: 5]) for i in range(n)])
    excite = np.convolve(np.clip(db - local, 0, 30), np.ones(3) / 3, mode="same")
    score = (excite - excite.mean()) / (excite.std() + 1e-6)
    if heatmap:
        score = score + 2.5 * _heat_curve(heatmap, n)
    score[:180] = -99            # skip the starting screen
    score[-120:] = -99           # and the goodbye
    for a, b in used:            # and moments already clipped
        score[max(0, int(a) - 30): int(b) + 30] = -99
    picks = []
    for i in np.argsort(-score):
        if score[i] < 0.5 or len(picks) >= k:
            break
        if all(abs(i - p) > 120 for p in picks):
            picks.append(int(i))
    wins = []
    for p in sorted(picks):
        hm = f", replay heat {_heat_curve(heatmap, n)[p]:.2f}" if heatmap else ""
        wins.append({"start": max(0, p - before), "end": min(n, p + after), "peak": p,
                     "why": f"loudness +{excite[p]:.0f} dB over the stream around it{hm}", "score": float(score[p])})
    return wins


def scan(stream, work):
    """Audio -> hot windows with transcripts. Returns (windows, info); the downloaded audio is deleted after."""
    info = {**stream}
    if "youtube" in (stream.get("extractor") or "").lower() or "youtu" in stream["url"]:
        try:
            info = {**stream, **ytdl.info(stream["url"])}
        except RuntimeError as e:
            store.log("info_failed", url=stream["url"], error=str(e))
    store.log("downloading_audio", streamer=stream["streamer"], title=stream["title"][:80])
    audio = ytdl.audio(stream["url"], store.SRC / f"{stream['id']}.audio")
    try:
        db = loudness(audio)
        info["duration"] = info.get("duration") or len(db)
        used = _mined().get(stream["id"], {}).get("used", [])
        wins = hot_windows(db, info.get("heatmap") or [], used)
        for w in wins:
            w["transcript"] = editor.transcribe_range(audio, w["start"], w["end"])
    finally:
        # The whole stream's audio (often 400 MB+) is only needed to find the moments: delete it right away.
        if os.path.exists(audio):
            os.remove(audio)
    store.log("scanned", streamer=stream["streamer"], id=stream["id"], windows=len(wins), seconds=len(db))
    return wins, info
