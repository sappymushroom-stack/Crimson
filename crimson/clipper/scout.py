"""What's going viral: the most-viewed clips other channels posted of each streamer this week.

YouTube: search sorted by views, uploaded this week (yt-dlp, no key needed).
Instagram: top posts for each streamer's hashtag, through the official Graph API. That only works with a
Facebook-login token (IG_API_HOST=graph.facebook.com, see crimson/reels/SETUP.md); otherwise it's skipped.

These are only read as signals (topics, titles, lengths, view counts). Nothing here is downloaded or reposted.
"""
import re

from . import director, store, ytdl

EVERY_H = 24


def _youtube(name, cfg):
    q = cfg.get("search") or name
    seen, out = set(), []
    for query in (q, f"{q} clip", f"{q} #shorts"):
        try:
            for e in ytdl.search(query, n=20):
                if e["id"] in seen or not e["views"]:
                    continue
                seen.add(e["id"])
                out.append({**e, "source": "youtube"})
        except RuntimeError as err:
            store.log("scout_search_failed", query=query, error=str(err))
    # Only clips about him (the title names him), most viewed first.
    first = q.split()[0].lower()
    out = [e for e in out if first in e["title"].lower() or first in e["channel"].lower()]
    return sorted(out, key=lambda e: -e["views"])[:25]


def _instagram(name, cfg):
    from crimson.reels import graph
    if not graph.ready() or "facebook" not in graph.HOST:
        return []
    tag = re.sub(r"[^a-z0-9]", "", (cfg.get("search") or name).lower())
    try:
        uid = graph.user_id()
        hid = graph.call("GET", "ig_hashtag_search", user_id=uid, q=tag)["data"][0]["id"]
        media = graph.call("GET", f"{hid}/top_media", user_id=uid, limit=30,
                           fields="caption,media_type,like_count,comments_count,permalink,timestamp")["data"]
    except Exception as e:
        store.log("scout_instagram_failed", streamer=name, error=str(e)[:200])
        return []
    return [{"source": "instagram", "title": (m.get("caption") or "")[:150], "views": m.get("like_count") or 0,
             "comments": m.get("comments_count") or 0, "url": m.get("permalink"), "duration": 0}
            for m in media if m.get("media_type") == "VIDEO"]


def scan():
    """Scan every streamer, then have Claude say what's hot. Saves data/clipper/trends.json."""
    found = {}
    for name, cfg in store.streamers().items():
        yt, ig = _youtube(name, cfg), _instagram(name, cfg)
        found[name] = {"top": yt[:15], "instagram": sorted(ig, key=lambda m: -m["views"])[:10],
                       "total_views": sum(e["views"] for e in yt)}
        store.log("scouted", streamer=name, youtube=len(yt), instagram=len(ig),
                  best=yt[0]["views"] if yt else 0)
    lines = []
    for name, f in found.items():
        lines.append(f"\n{name} (total views of this week's top clips: {f['total_views']:,}):")
        lines += [f"  YouTube {e['views']:,} views, {e['duration'] or '?'}s, by {e['channel']}: {e['title']}"
                  for e in f["top"]]
        lines += [f"  Instagram {m['views']:,} likes: {m['title'][:120]}" for m in f["instagram"]]
    prompt = f"""These are the most-viewed clips other channels posted this week of the streamers we clip
(views, length, channel, title):
{chr(10).join(lines)}

Work out what's hot right now, for a clip channel deciding what to cut next: which streamers are getting the
most attention, which events/storylines/people are blowing up, what kind of moments get the views, and what the
winning titles and lengths look like. Be specific (names, events), short.
Reply with ONLY JSON:
{{"summary": "2-3 sentences", "hot_streamers": ["..."], "title_patterns": ["..."], "best_length_s": [15, 40],
 "streamers": {{"<name>": {{"summary": "what's hot about him this week, 1-2 sentences", "storylines": ["..."]}}}}}}"""
    try:
        read = director.ask(prompt, store.WORK)
    except Exception as e:
        store.log("scout_claude_failed", error=str(e)[:200])
        read = {"summary": "", "streamers": {}}
    per = read.get("streamers") or {}
    trends = {"scanned_at": store.now(), "summary": read.get("summary", ""),
              "hot_streamers": read.get("hot_streamers", []), "title_patterns": read.get("title_patterns", []),
              "best_length_s": read.get("best_length_s"),
              "streamers": {n: {**f, **(per.get(n) or {})} for n, f in found.items()}}
    store.write(store.TRENDS, trends)
    return trends


def due():
    t = store.read(store.TRENDS, {})
    return store.age_days(t.get("scanned_at")) * 24 >= EVERY_H


def heat(name):
    """How hot a streamer is this week, 0..1, relative to the others (used to choose who to clip)."""
    t = store.read(store.TRENDS, {}).get("streamers", {})
    views = {n: v.get("total_views", 0) for n, v in t.items()}
    top = max(views.values() or [0])
    return views.get(name, 0) / top if top else 0.5


if __name__ == "__main__":
    t = scan()
    print(t["summary"])
