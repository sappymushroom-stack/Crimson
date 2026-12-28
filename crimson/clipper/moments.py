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
MAX_AGE_DAYS = 21
MAX_PASSES = 3              # a long stream holds more than 3 clips: go back for more (used moments are skipped)
REMINE_MIN_S = 2 * 3600    # only streams this long are worth a second or third pass
WINDOWS = 10
FAIL_REST_S = 3 * 3600     # a download that failed: leave that stream alone this long
MAX_FAILS = 4               # and give up on it after this many


# ---------------------------------------------------------------- which stream to mine next
def _mined():
    return store.read(store.SOURCES, {})


def mark_mined(stream_id, **info):
    with store.locked(store.SOURCES, {}) as s:
        e = s.setdefault(stream_id, {"mined_at": store.now(), "used": [], "passes": 0})
        e.update(info)
        e["passes"] = e.get("passes", 1) + 1     # older entries (no count yet) were mined once
        e["mined_at"] = store.now()
        e.pop("fails", None)
        e.pop("failed_at", None)


def mark_failed(stream_id, **info):
    """The stream couldn't be read. That isn't a look at it; it just rests before the next try."""
    with store.locked(store.SOURCES, {}) as s:
        e = s.setdefault(stream_id, {"mined_at": "", "used": [], "passes": 0})
        e.update(info)
        e["fails"], e["failed_at"] = e.get("fails", 0) + 1, time.time()


def mark_passed(stream_id, spans):
    """Moments Claude saw and turned down: the next look skips them and finds new ones."""
    with store.locked(store.SOURCES, {}) as s:
        e = s.setdefault(stream_id, {"mined_at": "", "used": [], "passes": 0})
        e.setdefault("passed", []).extend([a, b] for a, b in spans)


def mark_dry(stream_id):
    """Nothing good left in this stream: don't go back."""
    with store.locked(store.SOURCES, {}) as s:
        if stream_id in s:
            s[stream_id]["dry"] = True


def mark_used(stream_id, start, end):
    with store.locked(store.SOURCES, {}) as s:
        s.setdefault(stream_id, {"mined_at": store.now(), "used": [], "passes": 0})["used"].append([start, end])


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
    """The streamer's recent full streams: unmined first (newest first), then long ones worth another pass."""
    mined, out, again = _mined(), [], []
    for url in cfg.get("sources", []):
        try:
            items = ytdl.listing(url, n=10)
        except RuntimeError as e:
            store.log("source_list_failed", streamer=name, url=url, error=str(e))
            continue
        for e in items:
            if e.get("live") == "is_live" or not e["url"]:
                continue
            if not e["duration"] or e["duration"] < MIN_STREAM_S:  # 0 = live right now or unknown
                continue
            if not _age_ok(e["date"]):
                continue
            m = mined.get(e["id"])
            if m and (m.get("fails", 0) >= MAX_FAILS or time.time() - m.get("failed_at", 0) < FAIL_REST_S):
                continue
            if not m or not m.get("passes", 1):
                out.append({**e, "streamer": name})
            elif not m.get("dry") and m.get("passes", 1) < MAX_PASSES and e["duration"] >= REMINE_MIN_S:
                again.append({**e, "streamer": name})
    return out + again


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
        # A cut-off download (or one ffmpeg can only read the start of) must not look like a boring stream.
        if len(db) < 0.7 * (info.get("duration") or 0):
            raise RuntimeError(f"Only {len(db)} of {int(info['duration'])} seconds of the stream could be read.")
        info["duration"] = info.get("duration") or len(db)
        m = _mined().get(stream["id"], {})
        used = m.get("used", []) + m.get("passed", [])
        wins = hot_windows(db, info.get("heatmap") or [], used)
        for w in wins:
            w["transcript"] = editor.transcribe_range(audio, w["start"], w["end"])
    finally:
        # The whole stream's audio (often 400 MB+) is only needed to find the moments: delete it right away.
        if os.path.exists(audio):
            os.remove(audio)
    store.log("scanned", streamer=stream["streamer"], id=stream["id"], windows=len(wins), seconds=len(db))
    return wins, info
