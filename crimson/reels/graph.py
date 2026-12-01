"""The official Instagram API (Creator or Business account).

.env settings:
  IG_ACCESS_TOKEN   long-lived token (never print it or paste it into chat)
  IG_USER_ID        optional; found from the token when empty
  IG_API_HOST       graph.instagram.com (Instagram Login, the default) or graph.facebook.com (Facebook Login)
  IG_API_VERSION    default v23.0

Instagram Login tokens last 60 days; refresh_token() renews them and keeps the new one in data/reels/token.json.
"""
import time

import httpx

from crimson import config

from . import store

HOST = config.get("IG_API_HOST", "graph.instagram.com")
VERSION = config.get("IG_API_VERSION", "v23.0")
BASE = f"https://{HOST}/{VERSION}"
REFRESH_EVERY = 20 * 86400


class IGError(Exception):
    pass


def token():
    saved = store.read(store.TOKEN, {})
    env = config.get("IG_ACCESS_TOKEN")
    # A token pasted into .env after the last refresh wins over the saved one.
    if saved.get("token") and saved.get("env_hint") == env[-8:]:
        return saved["token"]
    return env


def ready():
    t = token()
    return bool(t) and "your" not in t.lower()


def _clean(text):
    t = token()
    return str(text).replace(t, "***") if t else str(text)


def call(method, path, timeout=60, **params):
    if not ready():
        raise IGError("No Instagram token yet. Put IG_ACCESS_TOKEN in .env (see crimson/reels/SETUP.md).")
    url = path if path.startswith("http") else f"{BASE}/{path.lstrip('/')}"
    params["access_token"] = token()
    try:
        r = httpx.request(method, url, params=params if method == "GET" else None,
                          data=params if method != "GET" else None, timeout=timeout)
        body = r.json()
    except Exception as e:
        raise IGError(_clean(f"Instagram request failed: {e}")) from None
    if r.status_code >= 400 or "error" in body:
        err = body.get("error", {})
        raise IGError(_clean(f"Instagram said: {err.get('message') or body} (code {err.get('code')})"))
    return body


_me = {}


def user_id():
    if config.get("IG_USER_ID"):
        return config.get("IG_USER_ID")
    if not _me:
        fields = "user_id,username" if "instagram" in HOST else "id,username"
        _me.update(call("GET", "me", fields=fields))
    return _me.get("user_id") or _me.get("id")


def username():
    user_id()
    return _me.get("username", "")


def all_media(limit=200):
    """Your posts, newest first."""
    fields = ("id,caption,media_type,media_product_type,timestamp,permalink,thumbnail_url,media_url,"
              "like_count,comments_count")
    out, page = [], call("GET", f"{user_id()}/media", fields=fields, limit=50)
    while True:
        out += page.get("data", [])
        nxt = page.get("paging", {}).get("next")
        if not nxt or len(out) >= limit:
            return out[:limit]
        try:
            page = httpx.get(nxt, timeout=60).json()
        except Exception:
            return out


# Instagram renames metrics now and then, so ask for all and fall back to the ones it accepts.
METRICS = {
    "REELS": ["views", "reach", "likes", "comments", "shares", "saved", "total_interactions",
              "ig_reels_avg_watch_time", "ig_reels_video_view_total_time"],
    "FEED": ["views", "reach", "likes", "comments", "shares", "saved", "total_interactions"],
}
_ok_metrics = {}


def insights(media):
    kind = "REELS" if media.get("media_product_type") == "REELS" else "FEED"
    if media.get("media_type") == "CAROUSEL_ALBUM":
        kind = "FEED"
    wanted = _ok_metrics.get(kind, METRICS[kind])
    try:
        rows = call("GET", f"{media['id']}/insights", metric=",".join(wanted)).get("data", [])
    except IGError:
        ok, rows = [], []
        for m in METRICS[kind]:     # find which metrics this account/version accepts
            try:
                rows += call("GET", f"{media['id']}/insights", metric=m).get("data", [])
                ok.append(m)
            except IGError:
                pass
        _ok_metrics[kind] = ok or METRICS[kind]
    out = {}
    for row in rows:
        vals = row.get("values") or [{}]
        out[row["name"]] = row.get("total_value", {}).get("value", vals[0].get("value"))
    return out


def followers():
    try:
        return call("GET", user_id(), fields="followers_count").get("followers_count")
    except IGError:
        return None


def publish_reel(path, caption, on_step=lambda s: None):
    """Upload a finished video straight from this Mac and publish it as a Reel. Returns (media_id, permalink)."""
    data = open(path, "rb").read()
    uid = user_id()
    on_step("creating container")
    box = call("POST", f"{uid}/media", media_type="REELS", upload_type="resumable",
               caption=caption, share_to_feed="true")
    cid = box["id"]
    upload_url = box.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{VERSION}/{cid}"
    on_step("uploading")
    try:
        r = httpx.post(upload_url, content=data, timeout=600, headers={
            "Authorization": f"OAuth {token()}", "offset": "0", "file_size": str(len(data))})
        if r.status_code >= 400:
            raise IGError(_clean(f"Upload failed: {r.text[:300]}"))
    except httpx.HTTPError as e:
        raise IGError(_clean(f"Upload failed: {e}")) from None
    on_step("processing")
    for _ in range(90):  # up to 15 minutes
        st = call("GET", cid, fields="status_code,status")
        if st.get("status_code") == "FINISHED":
            break
        if st.get("status_code") in ("ERROR", "EXPIRED"):
            raise IGError(f"Instagram couldn't process the video: {st.get('status')}")
        time.sleep(10)
    else:
        raise IGError("Instagram took too long to process the video.")
    on_step("publishing")
    mid = call("POST", f"{uid}/media_publish", creation_id=cid)["id"]
    try:
        link = call("GET", mid, fields="permalink").get("permalink", "")
    except IGError:
        link = ""
    return mid, link


def refresh_token(force=False):
    """Renew an Instagram Login token before its 60 days run out. Facebook Login tokens are left alone."""
    if "instagram" not in HOST or not ready():
        return "skipped"
    saved = store.read(store.TOKEN, {})
    if not force and time.time() - saved.get("refreshed", 0) < REFRESH_EVERY:
        return "fresh"
    body = call("GET", "https://graph.instagram.com/refresh_access_token", grant_type="ig_refresh_token")
    store.write(store.TOKEN, {"token": body["access_token"], "refreshed": time.time(),
                              "env_hint": config.get("IG_ACCESS_TOKEN")[-8:]}, private=True)
    store.log("token_refreshed", expires_in_days=round(body.get("expires_in", 0) / 86400))
    return "refreshed"
