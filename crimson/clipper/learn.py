"""Learning from our own results.

Twice a week at 4 AM, Sundays and Wednesdays (user's choice, Dec 8 2026), checkup(): sync_stats() reads the views of everything we posted (the YouTube API when signed in, otherwise the
public numbers on the channel page) and keeps a history in data/clipper/stats.json.
then review() compares every video to our own median for its kind (Shorts vs long-form) once it's at
least 2 days old. Winners and flops, with everything we know about how each was made, go to Claude, which
rewrites the playbook (what works, what to fix, streamer weights, best hours, one experiment for next week).
The director reads that playbook before every edit, and the scheduler uses its hours and weights.
"""
import json
import re
import statistics
import subprocess
import time
from datetime import datetime

from . import director, store, youtube, ytdl

CHECKUP_DAYS = (6, 2)   # Sunday and Wednesday (Monday = 0)
CHECKUP_HOUR = 4       # 4 AM
CATCH_UP_D = 4.5        # missed one (Mac asleep)? run at the next 4 AM, any day
REVIEW_EVERY_D = 7
MIN_AGE_D = 2


def _norm(title):
    return re.sub(r"[^a-z0-9]", "", title.lower().replace("#shorts", ""))[:50]


def posted():
    return [i for i in store.queue() if i["status"] in ("posted", "sent_manual") and i.get("kind") in ("short", "long")]


def _match_manual(items):
    """Manual uploads: find their video ids on our channel by title."""
    url = store.settings()["channel_url"]
    missing = [i for i in items if not i.get("video_id")]
    if not missing or not url:
        return {}
    found = {}
    by_title = {_norm(v["title"]): v for v in ytdl.channel_videos(url)}
    for i in missing:
        v = by_title.get(_norm(i["title"]))
        if v:
            found[i["id"]] = v["id"]
            store.update(i["id"], video_id=v["id"], link=f"https://www.youtube.com/watch?v={v['id']}")
    return found


def sync_stats():
    items = posted()
    _match_manual(items)
    items = [i for i in posted() if i.get("video_id")]
    if not items:
        store.write(store.STATS, {**store.read(store.STATS, {}), "synced_at": store.now()})
        return "Nothing posted that I can find on the channel yet."
    ids = [i["video_id"] for i in items]
    nums, ret = {}, {}
    if youtube.ready():
        try:
            nums, ret = youtube.stats(ids), youtube.retention(ids)
        except youtube.YTError as e:
            store.log("stats_api_failed", error=str(e))
    if not nums:   # no API: the public numbers per video (views, likes, comments)
        for vid in ids:
            try:
                info = ytdl.info(f"https://www.youtube.com/watch?v={vid}")
                nums[vid] = {"views": info.get("views"), "likes": info.get("likes"), "comments": info.get("comments")}
            except Exception as e:
                store.log("stats_read_failed", video=vid, error=str(e)[:150])
        nums = {k: v for k, v in nums.items() if v.get("views") is not None}
    if not nums and store.settings()["channel_url"]:
        nums = {v["id"]: {"views": v["views"]} for v in ytdl.channel_videos(store.settings()["channel_url"])}
    if store.settings().get("upload") == "browser":   # Studio's own analytics: retention, swipe-aways, sources
        try:
            from . import studio
            fresh = [i["video_id"] for i in items if store.age_days(i.get("posted_at")) <= 14][-30:]   # enough to learn from
            for vid, text in studio.analytics(fresh).items():
                ret.setdefault(vid, {})["studio"] = text
        except Exception as e:
            store.log("studio_analytics_failed", error=str(e)[:200])
    st = store.read(store.STATS, {})
    hist = st.setdefault("videos", {})
    for i in items:
        n = nums.get(i["video_id"])
        if not n:
            continue
        snap = {"at": store.now(), **n, **ret.get(i["video_id"], {})}
        hist.setdefault(i["video_id"], []).append(snap)
        store.update(i["id"], **{k: v for k, v in snap.items() if k != "at"}, stats_at=snap["at"])
    st["synced_at"] = store.now()
    store.write(store.STATS, st)
    store.log("stats_synced", videos=len(items), with_numbers=len(nums))
    return f"Updated stats for {len(items)} videos."


def stats_due(now=None):
    """Checkup time: 4 AM on a checkup day (once), or the first 4 AM after a missed one."""
    now = now or datetime.now()
    if now.hour != CHECKUP_HOUR:
        return False
    last = store.read(store.STATS, {}).get("synced_at")
    age = (now - datetime.fromisoformat(last)).total_seconds() / 86400 if last else 99
    if age < 0.5:          # already ran this morning
        return False
    return now.weekday() in CHECKUP_DAYS or age >= CATCH_UP_D


def scored():
    """Posted videos old enough to judge, each with vs_avg = views / our median for that kind."""
    items = [i for i in posted() if i.get("views") is not None and store.age_days(i.get("posted_at")) >= MIN_AGE_D]
    for kind in ("short", "long"):
        group = [i for i in items if i["kind"] == kind]
        if not group:
            continue
        med = statistics.median(i["views"] for i in group) or 1
        for i in group:
            i["vs_avg"] = round(i["views"] / med, 2)
    return sorted(items, key=lambda i: -i.get("vs_avg", 0))


def _row(i):
    hour = i.get("posted_at", "")[11:13]
    bits = [f"{i['kind'].upper()} {i.get('vs_avg', '?')}x vs avg, {i['views']:,} views",
            f"likes {i.get('likes', '?')}, comments {i.get('comments', '?')}"]
    if i.get("likes") is not None and i.get("views"):
        bits.append(f"{1000 * i['likes'] / i['views']:.0f} likes per 1k views")
    if i.get("avg_percent") is not None:
        bits.append(f"watched {i['avg_percent']:.0f}% on average ({i.get('avg_seconds', 0):.0f}s)")
    bits += [f"streamer {i.get('streamer', '?')}", f"{i.get('seconds', '?')}s long", f"posted at {hour}:00",
             f"title \"{i['title']}\""]
    if i["kind"] == "short":
        m = i.get("music")
        bits.append(f"music: {m['mood']} {m['genre']} ({m['title']}, {m['volume']})" if m else "music: none")
        bits.append("cold open: yes" if i.get("tease") else "cold open: no")
        if i.get("story"):
            bits.append("story cards: " + " / ".join(str(c.get("text", "")) for c in i["story"] if isinstance(c, dict)))
        if i.get("qa"):
            bits.append(f"our check: first second {i['qa'].get('first_second')}, hook {i['qa'].get('hook')}")
        bits += [f"hook \"{i.get('hook', '')}\"", f"framing {i.get('layout')}", f"captions {i.get('captions')}",
                 f"moment: {i.get('what', '')}", f"our predicted score {i.get('score', '?')}"]
    if i.get("experiment"):
        bits.append(f"EXPERIMENT: {i['experiment']}")
    row = " | ".join(bits)
    if i.get("studio"):
        row += "\n    STUDIO ANALYTICS: " + i["studio"].replace("\n", "\n    ")
    return row


def checkup():
    """The twice-a-week analytics checkup: read the numbers once, then review if enough videos are old enough."""
    sync_stats()
    if len(scored()) >= 3:
        return review(force=True, sync=False)
    store.log("checkup", judged=len(scored()))
    return "Stats updated; not enough videos old enough to judge yet."


def review(force=False, sync=True):
    """The weekly review. Returns a short summary for Crimson to say."""
    if not force and not review_due():
        return "Not time for the weekly review yet."
    if sync:
        sync_stats()
    items = scored()
    if len(items) < 3:
        store.log("review_skipped", judged=len(items))
        return f"Only {len(items)} videos are old enough to judge. I'll review once there are a few more."
    text = "\n".join(_row(i) for i in items)
    out = director.review(text, store.WORK)
    old = store.read(store.PLAYBOOK, {})
    history = (old.get("history") or [])[-11:] + [{"at": store.now(), "summary": out.get("summary", ""),
                                                   "experiment": old.get("experiment", "")}]
    pb = {**out, "updated_at": store.now(), "judged": len(items), "history": history}
    store.write(store.PLAYBOOK, pb)
    day = time.strftime("%Y-%m-%d")
    report = [f"# Clip channel weekly review, {day}", "", out.get("summary", ""), "",
              "## What worked", *[f"- {w}" for w in out.get("works", [])], "",
              "## What flopped", *[f"- {w}" for w in out.get("flops", [])], "",
              "## Changes for next week", *[f"- {w}" for w in out.get("fixes", [])],
              f"- Experiment: {out.get('experiment', '')}", "",
              "## Streamer weights", "```", json.dumps(out.get("streamer_weights", {}), indent=1), "```", "",
              f"Music: {out.get('music_style', '')}", "",
              "## Every video judged (best first)", *[f"- {_row(i).split(chr(10))[0]}" for i in items]]
    (store.REPORTS / f"{day}.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    store.log("reviewed", judged=len(items), summary=out.get("summary", "")[:200])
    subprocess.run(["osascript", "-e", 'display notification "Weekly review is in: data/clipper/reports" '
                    'with title "Crimson Clips"'], capture_output=True, timeout=10)
    return out.get("summary", "Reviewed.")


def review_due():
    return store.age_days(store.read(store.PLAYBOOK, {}).get("updated_at")) >= REVIEW_EVERY_D


def best_hours():
    s = store.settings()
    if s["hours"]:
        return s["hours"]
    hrs = store.read(store.PLAYBOOK, {}).get("best_hours") or [12, 17, 21]
    return sorted(int(h) % 24 for h in hrs)[: s["shorts_per_day"]]
