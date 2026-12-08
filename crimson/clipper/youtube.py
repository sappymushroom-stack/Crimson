"""The official YouTube API: sign in once (OAuth, in your browser), then upload and read our own stats.

Setup (SETUP.md): a Google Cloud project with "YouTube Data API v3" and "YouTube Analytics API" turned on,
an OAuth client of type "Desktop app", and its JSON saved as data/clipper/client_secret.json.
Then `crimson clips connect` opens the Google sign-in page; the token is kept in data/clipper/youtube_token.json
(chmod 600) and refreshed on its own.

Heads-up from Google's rules: until the Cloud project passes YouTube's (free) API audit, videos uploaded
through the API are locked to private. Until then the bot runs in manual mode (bot.py) and you upload in
YouTube Studio; after approval, set `crimson clips upload api`.
"""
import http.server
import json
import secrets
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

import httpx

from . import store

SCOPES = ["https://www.googleapis.com/auth/youtube.upload", "https://www.googleapis.com/auth/youtube.readonly",
          "https://www.googleapis.com/auth/yt-analytics.readonly"]
API = "https://www.googleapis.com/youtube/v3"


class YTError(Exception):
    pass


def _client():
    c = store.read(store.CLIENT_SECRET, {})
    c = c.get("installed") or c.get("web") or {}
    if not c.get("client_id"):
        raise YTError("No Google OAuth client yet. Save it as data/clipper/client_secret.json (see crimson/clipper/SETUP.md).")
    return c


def ready():
    return bool(store.read(store.TOKEN, {}).get("refresh_token"))


def connect(timeout=300):
    """One-time sign-in: opens Google's consent page and catches the answer on a local port."""
    c = _client()
    state, got = secrets.token_urlsafe(16), {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if q.get("state", [""])[0] == state:
                got.update({k: v[0] for k, v in q.items()})
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(b"<h2>Crimson is connected to YouTube. You can close this tab.</h2>")

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    redirect = f"http://127.0.0.1:{srv.server_port}"
    url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode({
        "client_id": c["client_id"], "redirect_uri": redirect, "response_type": "code", "scope": " ".join(SCOPES),
        "access_type": "offline", "prompt": "consent", "state": state})
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    webbrowser.open(url)
    print("Opened Google's sign-in page. Pick the channel's Google account and allow access.")
    end = time.time() + timeout
    while "code" not in got and "error" not in got and time.time() < end:
        time.sleep(0.5)
    srv.shutdown()
    if "code" not in got:
        raise YTError(f"Sign-in didn't finish ({got.get('error', 'timed out')}).")
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "code": got["code"], "client_id": c["client_id"], "client_secret": c.get("client_secret", ""),
        "redirect_uri": redirect, "grant_type": "authorization_code"}, timeout=30)
    tok = r.json()
    if "refresh_token" not in tok:
        raise YTError(f"Google didn't give a token: {tok.get('error_description') or tok.get('error')}")
    tok["expires_at"] = time.time() + tok.get("expires_in", 3600) - 60
    store.write(store.TOKEN, tok, private=True)
    store.log("youtube_connected")
    return channel()


def _access():
    tok = store.read(store.TOKEN, {})
    if not tok.get("refresh_token"):
        raise YTError("YouTube isn't connected. Run: crimson clips connect")
    if time.time() < tok.get("expires_at", 0):
        return tok["access_token"]
    c = _client()
    r = httpx.post("https://oauth2.googleapis.com/token", data={
        "client_id": c["client_id"], "client_secret": c.get("client_secret", ""),
        "refresh_token": tok["refresh_token"], "grant_type": "refresh_token"}, timeout=30).json()
    if "access_token" not in r:
        raise YTError(f"YouTube sign-in expired ({r.get('error')}). Run: crimson clips connect")
    tok.update(access_token=r["access_token"], expires_at=time.time() + r.get("expires_in", 3600) - 60)
    store.write(store.TOKEN, tok, private=True)
    return tok["access_token"]


def call(method, url, **kw):
    url = url if url.startswith("http") else f"{API}/{url.lstrip('/')}"
    r = httpx.request(method, url, headers={"Authorization": f"Bearer {_access()}", **kw.pop("headers", {})},
                      timeout=kw.pop("timeout", 60), **kw)
    if r.status_code >= 400:
        try:
            msg = r.json()["error"]["message"]
        except Exception:
            msg = r.text[:200]
        raise YTError(f"YouTube said: {msg}")
    return r.json() if r.content else {}


def channel():
    items = call("GET", "channels", params={"part": "snippet,statistics", "mine": "true"}).get("items", [])
    if not items:
        raise YTError("That Google account has no YouTube channel.")
    c = items[0]
    return {"id": c["id"], "title": c["snippet"]["title"], "subs": int(c["statistics"].get("subscriberCount", 0)),
            "url": f"https://www.youtube.com/channel/{c['id']}"}


def upload(path, title, description, tags, privacy="public", thumb=None, on_step=lambda s: None):
    """Resumable upload. Returns (video_id, link)."""
    path = Path(path)
    meta = {"snippet": {"title": title[:100], "description": description[:5000], "tags": tags[:30],
                        "categoryId": "24"},  # Entertainment
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False}}
    on_step("starting upload")
    r = httpx.post("https://www.googleapis.com/upload/youtube/v3/videos",
                   params={"uploadType": "resumable", "part": "snippet,status"},
                   headers={"Authorization": f"Bearer {_access()}", "Content-Type": "application/json",
                            "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(path.stat().st_size)},
                   content=json.dumps(meta), timeout=60)
    if r.status_code >= 400 or "location" not in r.headers:
        raise YTError(f"Upload refused: {r.text[:200]}")
    on_step("sending video")
    with open(path, "rb") as f:  # streamed from disk, so a long video never sits in memory
        r = httpx.put(r.headers["location"], content=f, timeout=3600,
                      headers={"Content-Type": "video/mp4", "Content-Length": str(path.stat().st_size)})
    if r.status_code >= 400:
        raise YTError(f"Upload failed: {r.text[:200]}")
    vid = r.json()["id"]
    if thumb:
        try:
            with open(thumb, "rb") as f:
                httpx.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set", params={"videoId": vid},
                           headers={"Authorization": f"Bearer {_access()}", "Content-Type": "image/jpeg"},
                           content=f.read(), timeout=120)
        except Exception as e:  # custom thumbnails need a phone-verified channel
            store.log("thumbnail_failed", id=vid, error=str(e)[:200])
    return vid, f"https://www.youtube.com/watch?v={vid}"


def stats(video_ids):
    """Views, likes, comments for our videos (public numbers)."""
    out = {}
    ids = list(video_ids)
    for i in range(0, len(ids), 50):
        for v in call("GET", "videos", params={"part": "statistics", "id": ",".join(ids[i:i + 50])}).get("items", []):
            s = v["statistics"]
            out[v["id"]] = {"views": int(s.get("viewCount", 0)), "likes": int(s.get("likeCount", 0)),
                            "comments": int(s.get("commentCount", 0))}
    return out


def retention(video_ids, days=28):
    """Average % viewed and average seconds watched per video (YouTube Analytics; needs the sign-in)."""
    end = time.strftime("%Y-%m-%d")
    start = time.strftime("%Y-%m-%d", time.localtime(time.time() - days * 86400))
    try:
        r = call("GET", "https://youtubeanalytics.googleapis.com/v2/reports", params={
            "ids": "channel==MINE", "startDate": start, "endDate": end, "dimensions": "video",
            "metrics": "views,averageViewDuration,averageViewPercentage", "filters": "video==" + ",".join(video_ids[:200]),
            "maxResults": 200})
    except YTError as e:
        store.log("retention_failed", error=str(e)[:200])
        return {}
    return {row[0]: {"avg_seconds": row[2], "avg_percent": row[3]} for row in r.get("rows", [])}
