"""yt-dlp, run from the venv (with deno on PATH, which YouTube needs, and our bundled ffmpeg).

Everything returns plain dicts. Downloads only what's needed: audio to scan a stream, then just the seconds
of video we'll actually use (--download-sections).
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote_plus

from . import store

BIN = Path(sys.executable).parent
YTDLP = str(BIN / "yt-dlp")


def _ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args, timeout=600):
    env = {**os.environ, "PATH": f"{BIN}:{os.environ.get('PATH', '')}"}
    r = subprocess.run([YTDLP, "--no-warnings", "--ffmpeg-location", _ffmpeg(), *args],
                       capture_output=True, text=True, timeout=timeout, env=env)
    if r.returncode != 0 and not r.stdout.strip():
        last = (r.stderr.strip().splitlines() or ["yt-dlp failed"])[-1]
        raise RuntimeError(last[:300])
    return r.stdout


def _lines(out):
    for line in out.splitlines():
        try:
            yield json.loads(line)
        except ValueError:
            pass


def listing(url, n=10, timeout=180):
    """The newest n entries on a page (channel tab, search results), without downloading anything."""
    out = run(["--flat-playlist", "-I", f"1:{n}", "-j", url], timeout=timeout)
    items = []
    for e in _lines(out):
        items.append({
            "id": e.get("id"), "url": e.get("url") or e.get("webpage_url") or e.get("original_url"),
            "title": e.get("title") or "", "channel": e.get("channel") or e.get("uploader") or "",
            "channel_id": e.get("channel_id") or "", "views": e.get("view_count") or 0,
            "duration": e.get("duration") or 0, "date": e.get("upload_date") or e.get("timestamp") or "",
            "live": e.get("live_status"), "extractor": e.get("ie_key") or e.get("extractor_key") or "",
        })
    return items


# YouTube search filters: sort by view count + uploaded this week / today.
WEEK_BY_VIEWS, TODAY_BY_VIEWS = "CAMSAggD", "CAMSAggC"


def search(query, n=20, sp=WEEK_BY_VIEWS):
    url = f"https://www.youtube.com/results?search_query={quote_plus(query)}&sp={sp}"
    return listing(url, n)


def info(url, timeout=180):
    """Full details of one video: duration, views, upload date and YouTube's 'most replayed' heatmap."""
    out = run(["--skip-download", "-j", url], timeout=timeout)
    e = next(_lines(out), None)
    if not e:
        raise RuntimeError("yt-dlp returned nothing for " + url)
    return {"id": e.get("id"), "url": e.get("webpage_url") or url, "title": e.get("title") or "",
            "duration": e.get("duration") or 0, "views": e.get("view_count") or 0,
            "likes": e.get("like_count") or 0, "comments": e.get("comment_count") or 0,
            "date": e.get("upload_date") or "", "channel": e.get("channel") or e.get("uploader") or "",
            "heatmap": e.get("heatmap") or [], "live": e.get("live_status"), "extractor": e.get("extractor_key")}


def audio(url, out_base, timeout=3600):
    """The audio of a whole stream, smallest format (we only measure loudness and transcribe it)."""
    out_base = Path(out_base)
    for old in out_base.parent.glob(out_base.name + ".*"):
        if old.suffix not in (".part", ".ytdl"):
            return old
    run(["-f", "worstaudio/bestaudio/worst", "-o", f"{out_base}.%(ext)s", "--no-playlist", url], timeout=timeout)
    got = [p for p in out_base.parent.glob(out_base.name + ".*") if p.suffix not in (".part", ".ytdl")]
    if not got:
        raise RuntimeError("Audio download failed.")
    return got[0]


def section(url, start, end, out_base, height=1080, timeout=1800):
    """Just start..end seconds of the video, up to 1080p."""
    out_base = Path(out_base)
    fmt = f"bv*[height<={height}]+ba/b[height<={height}]/bv*+ba/b"
    run(["-f", fmt, "--download-sections", f"*{start:.1f}-{end:.1f}", "--force-keyframes-at-cuts",
         "--merge-output-format", "mp4", "-o", f"{out_base}.%(ext)s", "--no-playlist", url], timeout=timeout)
    got = [p for p in out_base.parent.glob(out_base.name + ".*") if p.suffix not in (".part", ".ytdl")]
    if not got:
        raise RuntimeError("Video download failed.")
    return got[0]


def channel_videos(channel_url, n=60):
    """Our own channel's Shorts and videos with their view counts (for the weekly review; no sign-in needed)."""
    base = channel_url.rstrip("/")
    seen = {}
    for tab in ("shorts", "videos"):
        try:
            for e in listing(f"{base}/{tab}", n):
                seen[e["id"]] = {**e, "kind": "short" if tab == "shorts" else "long"}
        except RuntimeError as err:
            store.log("channel_read_failed", tab=tab, error=str(err))
    return list(seen.values())
