"""What does well on your account: pulls your posts and their stats, scores them, and asks Claude why.

Score (0-100) = the average of a post's percentile ranks among YOUR posts for reach, engagement rate
(likes + 2x comments + 3x saves + 4x shares, per person reached) and, for Reels, average watch time.
Posts younger than 2 days are left out of scoring; they're still growing.
"""
import time
from datetime import datetime

import httpx

from . import director, graph, store

DEFAULT_HOURS = [12, 17, 20]


def _when(post):
    return datetime.strptime(post["timestamp"], "%Y-%m-%dT%H:%M:%S%z").astimezone()


def _ranks(values):
    """Percentile rank (0-1) of each value; None stays None."""
    have = sorted(v for v in values if v is not None)
    if len(have) < 2:
        return [None if v is None else 0.5 for v in values]
    return [None if v is None else sum(x < v for x in have) / (len(have) - 1) for v in values]


def score(posts):
    old = [p for p in posts if time.time() - _when(p).timestamp() > 2 * 86400]
    reach = [p["stats"].get("reach") or p["stats"].get("views") for p in old]
    eng = []
    for p, r in zip(old, reach):
        s = p["stats"]
        acts = ((s.get("likes") or p.get("like_count") or 0) + 2 * (s.get("comments") or p.get("comments_count") or 0)
                + 3 * (s.get("saved") or 0) + 4 * (s.get("shares") or 0))
        eng.append(acts / r if r else None)
    watch = [p["stats"].get("ig_reels_avg_watch_time") for p in old]
    for p, *rk in zip(old, _ranks(reach), _ranks(eng), _ranks(watch)):
        got = [x for x in rk if x is not None]
        p["score"] = round(100 * sum(got) / len(got)) if got else None
    return sorted([p for p in old if p.get("score") is not None], key=lambda p: -p["score"])


def best_hours(scored, per_day):
    """The hours your posts did best at, at least 3 hours apart."""
    if len(scored) < 8:  # not enough history yet: common good Reels times
        return {1: [18], 2: [12, 19], 3: DEFAULT_HOURS, 4: [9, 13, 17, 21],
                5: [9, 12, 15, 18, 21]}.get(per_day, [9, 11, 14, 17, 19, 22])
    by_hour = {}
    for p in scored:
        by_hour.setdefault(_when(p).hour, []).append(p["score"])
    ranked = sorted(by_hour, key=lambda h: -(sum(by_hour[h]) / len(by_hour[h]) - 15 / len(by_hour[h])))
    picked = []
    for h in ranked + DEFAULT_HOURS:
        if all(abs(h - x) >= (3 if per_day <= 4 else 2) for x in picked) and 9 <= h <= 22:
            picked.append(h)
        if len(picked) == per_day:
            break
    return sorted(picked)


def sync(read_with_claude=True):
    """Refresh insights.json and profile.json. Returns a one-line report."""
    posts = graph.all_media()
    for p in posts:
        try:
            p["stats"] = graph.insights(p)
        except graph.IGError as e:
            p["stats"] = {"error": str(e)[:120]}
    made = {i.get("media_id"): i for i in store.queue() if i.get("media_id")}
    for p in posts:
        if p["id"] in made:
            p["bot"] = {k: made[p["id"]].get(k) for k in ("title", "seconds", "hook", "captions")}
    scored = score(posts)
    per_day = store.settings()["per_day"]
    store.write(store.INSIGHTS, {"synced": time.strftime("%Y-%m-%dT%H:%M:%S"), "followers": graph.followers(),
                                 "username": graph.username(), "posts": posts})
    profile = store.read(store.PROFILE, {})
    profile.update({"synced": time.strftime("%Y-%m-%dT%H:%M:%S"), "posts_scored": len(scored),
                    "best_hours": best_hours(scored, per_day)})
    if read_with_claude and len(scored) >= 4:
        try:
            profile.update(read_account(scored))
        except Exception as e:
            store.log("profile_failed", error=str(e)[:200])
    store.write(store.PROFILE, profile)
    store.log("insights_synced", posts=len(posts), scored=len(scored), hours=profile["best_hours"])
    return f"Read {len(posts)} posts ({len(scored)} scored). Best posting hours: {profile['best_hours']}."


def read_account(scored):
    folder = store.WORK / "account"
    folder.mkdir(exist_ok=True)
    for f in folder.glob("thumb_*.jpg"):
        f.unlink()
    show = scored[:12] + scored[-8:] if len(scored) > 20 else scored
    rows = []
    for p in show:
        rank = scored.index(p) + 1
        url = p.get("thumbnail_url") or (p.get("media_url") if p.get("media_type") == "IMAGE" else None)
        if url and (rank <= 8 or rank > len(scored) - 5):
            try:
                (folder / f"thumb_{rank}.jpg").write_bytes(httpx.get(url, timeout=30).content)
            except Exception:
                pass
        s = {k: v for k, v in p["stats"].items() if v is not None}
        rows.append(f"#{rank} score {p['score']} | {p.get('media_product_type')}/{p.get('media_type')} | "
                    f"posted {_when(p):%a %H:%M} | {s} | caption: {(p.get('caption') or '')[:160]!r}"
                    + (f" | made by the bot: {p['bot']}" if p.get("bot") else ""))
    return director.read_account("\n".join(rows), folder)


def due():
    """True when the stats are more than a day old."""
    synced = store.read(store.PROFILE, {}).get("synced")
    if not synced:
        return True
    return time.time() - time.mktime(time.strptime(synced, "%Y-%m-%dT%H:%M:%S")) > 86400
