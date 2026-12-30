"""The clipper bot: make_shorts() / make_long() -> queue -> (your OK, or auto) -> post at the right hour.

Posting:
  upload "api"     uploads through the YouTube API (needs `crimson clips connect`, and Google's API audit,
                   or the videos are stuck on private)
  upload "manual"  (the default) at posting time the video goes to ~/Movies/Crimson Clips/ with its title,
                   description and tags in a .txt (title + description also on the clipboard), YouTube Studio
                   opens, and you get a notification. The weekly review finds it on your channel by title.

tick() runs every few minutes inside the Crimson server. It scans trends once a day, refreshes our stats
daily, does the weekly review, keeps Shorts ready ahead, builds the long-form video on long_day, and posts.
"""
import random
import shutil
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path

from . import music, director, editor, learn, moments, people, scout, store, youtube, ytdl

_running = set()   # names of the background jobs going right now
_busy = {"making": False, "posting": False, "batch": False, "failed_at": 0, "what": ""}
_lock = threading.Lock()


def notify(text):
    safe = text.replace('"', "'")[:200]
    subprocess.run(["osascript", "-e", f'display notification "{safe}" with title "Crimson Clips"'],
                   capture_output=True, timeout=10)


def _single(what, fn, *args):
    with _lock:
        if _busy["making"]:
            raise RuntimeError(f"Already busy ({_busy['what']}).")
        _busy.update(making=True, what=what)
    try:
        return fn(*args)
    finally:
        _busy.update(making=False, what="")


def _quiet(fn, *args):
    try:
        return fn(*args)
    except Exception as e:
        store.log("background_failed", fn=getattr(fn, "__name__", "?"), error=str(e)[:300])
        return None


def _credit(streamer, stream=None):
    cfg = store.settings()["streamers"].get(streamer, {})
    lines = [f"Credit: {streamer}" + (f" ({cfg['credit']})" if cfg.get("credit") else "")]
    if stream and stream.get("url"):
        lines.append(f"From the stream: {stream['url']}")
    return "\n".join(lines)


# ---------------------------------------------------------------- Shorts
def make_shorts(streamer=None, n=3, url=None):
    """Mine one fresh stream (or the video at url) and queue up to n Shorts from it. Returns the queued items."""
    return _single("making Shorts", _make_shorts, streamer, n, url)


def _pick_stream(streamer, url=None):
    """A fresh stream: the chosen streamer first (weighted by playbook x trends), then the others."""
    if url:
        if not streamer:
            raise RuntimeError("Say whose video it is: crimson clips make \"Name\" <url>")
        return {**ytdl.info(url), "streamer": streamer}
    first = streamer or moments.choose_streamer()
    rest = [n for n in store.streamers() if n != first]
    random.shuffle(rest)
    for name in [first] + ([] if streamer else rest):
        streams = moments.fresh_streams(name, store.streamers(active=False).get(name, {}))
        if streams:
            return streams[0]
        store.log("no_fresh_streams", streamer=name)
    raise RuntimeError("No new streams to clip right now. I'll check again later.")


def _new_job():
    """A name for this batch that nothing else has, even if two jobs start in the same second (they'd overwrite
    each other's videos)."""
    while True:
        stamp = time.strftime("%Y%m%d-%H%M%S")
        try:
            (store.WORK / stamp).mkdir(parents=True)
            return stamp, store.WORK / stamp
        except FileExistsError:
            time.sleep(1)


def _make_shorts(streamer, n, url=None):
    stamp, work = _new_job()
    director.check_claude(work)
    stream = _pick_stream(streamer, url)
    name = stream["streamer"]
    store.log("mining", streamer=name, title=stream["title"][:80], url=stream["url"])
    about = {"streamer": name, "title": stream["title"], "url": stream["url"]}
    try:
        wins, info = moments.scan(stream, work)
    except Exception:
        moments.mark_failed(stream["id"], **about)
        raise
    if not wins:
        moments.mark_mined(stream["id"], **about)
        moments.mark_dry(stream["id"])
        raise RuntimeError(f"Nothing stood out in {name}'s stream '{stream['title'][:50]}'.")
    # Claude being down raises here, before anything is marked: the stream keeps its place in line.
    try:
        picks = director.pick_moments(name, info, wins, work, n=n)
    except director.ClaudeDown:
        raise
    except Exception:
        moments.mark_failed(stream["id"], **about)
        raise
    picks = sorted([p for p in picks if float(p.get("score", 0)) >= 6], key=lambda p: -float(p.get("score", 0)))[:n]
    # Windows with no pick were turned down; the next look skips them.
    moments.mark_passed(stream["id"], [(w["start"], w["end"]) for w in wins if not any(
        float(p["start"]) < w["end"] and float(p["end"]) > w["start"] for p in picks)])
    if not picks:
        moments.mark_mined(stream["id"], **about)
        raise RuntimeError(f"Claude didn't find a clip worth posting in '{stream['title'][:50]}'.")
    experiment = store.read(store.PLAYBOOK, {}).get("experiment", "")
    made, down = [], None
    for k, m in enumerate(picks):
        try:
            item = _one_short(stamp, k, name, stream, m, work, experiment if k == 0 else "")
            if item:
                made.append(item)
            else:
                moments.mark_passed(stream["id"], [(float(m["start"]), float(m["end"]))])
        except director.ClaudeDown as e:
            down = e
            break
        except Exception as e:
            store.log("short_failed", streamer=name, error=str(e)[:300])
    if down and not made:
        raise down
    moments.mark_mined(stream["id"], **about)
    if not made:
        raise RuntimeError("No clip from that stream was good enough. See logs/clipper.log.")
    return made


def _qa(name, video, plan, work, k):
    """The last check on the finished Short. If the checker itself fails, let the clip through (logged)."""
    try:
        cards = [c.get("at", 0) + 0.8 for c in plan.get("story") or [] if isinstance(c, dict)]
        sheet = editor.qa_sheet(video, work / f"qa{k + 1}.jpg", extra=cards)
        all_of_it = editor.strips(video, work / f"qa{k + 1}-all", (135, 240), 12, 5)
        return director.qa_short(name, sheet, plan, work, [p.name for p in all_of_it])
    except Exception as e:
        store.log("qa_failed", error=str(e)[:200])
        return {"pass": True, "why": "check failed to run"}


def _find_streamer(src, dur, name, m, work, k):
    """A people.Track that follows the streamer, or None (the editor then follows the biggest face, as before)."""
    found = None
    try:
        found = people.scan(src, dur, editor.ffmpeg())
        refs = people.pick(found, name, m.get("what", ""), director.ask, work, f"who{k + 1}.jpg")
        track = people.Track(found, refs) if refs else None
        store.log("streamer_found", clip=k, refs=len(refs), seen=track and round(track.seen(0, dur), 2))
        return track
    except director.ClaudeDown:
        raise
    except Exception as e:
        store.log("streamer_not_found", error=str(e)[:200])
        return None
    finally:
        if found:
            people.close(found)


def _things(show):
    """The plan's [start, end, x] stretches, minus any that don't make sense."""
    out = []
    for s in show if isinstance(show, list) else []:
        try:
            a, b, x = (float(v) for v in s)
        except (TypeError, ValueError):
            continue
        if b - a >= 1 and 0 <= x <= 1:
            out.append((a, b, x))
    return out[:3]


def _clear_opening(plan, track, dur):
    """A cold open where he can't be seen gets moved to the nearest clear view of him, or dropped."""
    tease = plan.get("tease")
    if not track or not isinstance(tease, list) or len(tease) != 2 or plan.get("tease_shows") == "thing":
        return
    a, b = float(tease[0]), float(tease[1])
    na, nb, share = track.best_near(a, b, 3, 0, dur) if track.clear(a, b) < 0.7 else (a, b, 1)
    plan["tease"] = [na, nb] if share >= 0.6 else None
    if plan["tease"] != tease:
        store.log("tease_moved", was=tease, now=plan["tease"])
    if plan["tease"] is None:      # everything timed on the finished Short moves up by the lost tease
        for c in plan.get("story") or []:
            if isinstance(c, dict):
                c["at"] = max(2.8, float(c.get("at", 0)) - (b - a))
        plan["punch"] = [float(p) - (b - a) for p in plan.get("punch") or [] if float(p) > b - a]


def _music_for(m):
    """The director's music call -> a library track (downloads more of that mood if needed), or None."""
    if not store.settings().get("library_music") or not isinstance(m, dict) or not m.get("use") or not m.get("mood"):
        return None
    try:
        recent = [i["music"]["title"] for i in store.queue()[-6:] if i.get("music")]
        t = music.pick(m["mood"], m.get("genre"), avoid=recent)
    except Exception as e:
        store.log("music_failed", error=str(e)[:200])
        return None
    return t and {**t, "volume": m.get("volume") if m.get("volume") in ("low", "medium", "high") else "low"}


def _hashtags(tags):
    """Tags as hashtags with no repeats ("Kai Cenat" and "kaicenat" are the same one)."""
    out, seen = [], set()
    for t in tags:   # keeps the case it was given ("TJR" stays #TJR); Claude's tags come in lowercase anyway
        h = "".join(ch for ch in str(t) if ch.isalnum())
        if h and h.lower() != "shorts" and h.lower() not in seen:
            out.append(h)
            seen.add(h.lower())
    return out


def _one_short(stamp, k, name, stream, m, work, experiment):
    a, b = max(0, float(m["start"]) - 8), float(m["end"]) + 8
    src = ytdl.section(stream["url"], a, b, store.SRC / f"{stream['id']}_{int(a)}")
    dur = editor.probe(src)["duration"]
    transcript = editor.transcribe_clip(src, name)
    clip = {"duration": dur, "transcript": transcript, "what": m.get("what", ""),
            "sheet": editor.frame_sheet(src, dur, work / f"moment{k + 1}.jpg", n=20),
            "strips": [p.name for p in editor.strips(src, work / f"every{k + 1}-", (256, 144), 6, 5)]}
    track = _find_streamer(src, dur, name, m, work, k)
    if track:
        spans = ", ".join(f"{x}-{y}" for x, y in track.clear_ranges()) or "never for long"
        clip["visible"] = (f"{name}'s face is fully in the picture and sharp only at these seconds: {spans}.\n"
                           "The first 1.5s viewers see (the tease, or the main cut's start without one) and the last 2s must "
                           "fall inside them, unless the frames show something even more striking there.\n")
    plan = director.plan_short(name, clip, work, experiment)
    if track:
        track.show = _things(plan.get("show"))
    _clear_opening(plan, track, dur)
    bank_entry = {"id": f"{stamp}-{k}", "streamer": name, "stream_id": stream["id"], "stream_url": stream["url"],
                  "stream_title": stream["title"], "src": str(src), "src_from": a, "what": m.get("what", ""),
                  "score": plan.get("score", m.get("score")), "found": store.now(),
                  "start": float(plan.get("start", 0)), "end": float(plan.get("end", dur)), "seconds": 0}
    if plan.get("keep") is False:   # a low score still gets made: it only decides the posting order
        store.log("short_dropped", why=plan.get("why", ""))
        return None
    out = store.OUT / f"{stamp}-{k}.mp4"
    song = _music_for(plan.get("music"))

    def render(hook):
        return editor.render_short(
            src, out, float(plan.get("start", 0)), float(plan.get("end", 30)),
            layout=plan.get("layout", "fill"), focus=plan.get("focus", 0.5), hook=str(hook or "")[:60],
            transcript=transcript, captions=plan.get("captions", True) is not False, streamer=name,
            music=song and {"file": song["file"], "volume": song["volume"], "start": min(song["seconds"] * 0.15, 20)},
            track=track, tease=plan.get("tease"), story=plan.get("story") or [], punch=plan.get("punch") or [])

    cut = render(plan.get("hook"))
    qa = _qa(name, out, plan, work, k)
    if not qa.get("pass") and qa.get("better_hook") and not qa.get("broken"):
        plan["hook"] = qa["better_hook"]           # one retry with the checker's hook
        cut = render(plan["hook"])
        qa = _qa(name, out, plan, work, k)
    passed = bool(qa.get("pass"))
    if not passed:
        store.log("short_failed_qa", title=plan.get("title", ""), qa=qa)
        if int(qa.get("first_second") or 0) <= 3 and int(qa.get("payoff") or 0) <= 3:
            out.unlink(missing_ok=True)       # hopeless: not even a backup
            return None
        # Kept as a backup: it only posts when no clip that passed is ready, so the daily 3 never run dry.
        plan["score"] = max(1, float(plan.get("score") or 6) - 3)
    if song:
        music.mark_used(song["title"])
    moments.mark_used(stream["id"], a + cut["start"], a + cut["end"])
    fixed = [str(h).lstrip("#") for h in store.settings()["streamers"].get(name, {}).get("hashtags", [])]
    tags = fixed + [str(t).lstrip("#") for t in (plan.get("tags") or []) if str(t).lstrip("#").lower() not in
                    {f.lower() for f in fixed}][:12]
    item = {
        "id": f"{stamp}-{k}", "kind": "short", "status": "ready", "created": store.now(), "streamer": name,
        "title": str(plan.get("title", ""))[:95] or f"{name} clip", "file": str(out),
        "description": (str(plan.get("description", "")).strip() + "\n\n" + _credit(name, stream)
                        + "\n\n#shorts " + " ".join("#" + t for t in _hashtags(fixed + tags)[:3 + len(fixed)])),
        "tags": tags, "hook": plan.get("hook", ""), "layout": plan.get("layout", "fill"),
        "captions": plan.get("captions", True), "what": m.get("what", ""), "trend": m.get("trend", ""),
        "score": plan.get("score"), "why": plan.get("why", ""), "experiment": experiment,
        "music": song and {k2: song[k2] for k2 in ("title", "artist", "mood", "genre", "volume")},
        "music_why": (plan.get("music") or {}).get("why", ""),
        "story": plan.get("story") or [], "punch": plan.get("punch") or [],
        "qa": {k2: qa.get(k2) for k2 in ("first_second", "hook", "payoff", "broken", "why")}, "qa_pass": passed,
        "stream_url": stream["url"], **cut,
    }
    store.add(item)
    with store.locked(store.MOMENTS, []) as bank:
        bank.append({**bank_entry, "start": cut["start"], "end": cut["end"], "seconds": cut["seconds"],
                     "short_id": item["id"]})
    store.log("made_short", id=item["id"], streamer=name, title=item["title"], seconds=item["seconds"])
    return item


# ---------------------------------------------------------------- long-form
def make_long():
    return _single("making the long video", _make_long)


def _make_long():
    stamp = time.strftime("%Y%m%d-%H%M%S")
    work = store.WORK / f"long-{stamp}"
    work.mkdir(parents=True, exist_ok=True)
    views = {i["id"]: i.get("views") for i in store.queue() if i.get("kind") == "short"}
    bank = [m for m in store.read(store.MOMENTS, []) if store.age_days(m["found"]) <= 8 and not m.get("in_long")
            and Path(m["src"]).exists()]
    for m in bank:
        m["short_views"] = views.get(m.get("short_id"))
    if len(bank) < 6:
        raise RuntimeError(f"Only {len(bank)} good moments this week; the long video needs at least 6.")
    plan = director.plan_long(bank, work)
    order = [i for i in plan.get("order", []) if isinstance(i, int) and 1 <= i <= len(bank)]
    if plan.get("keep") is False or len(order) < 5:
        raise RuntimeError(f"Claude passed on a long video this week: {plan.get('why', '')}")
    labels = plan.get("labels") or []
    pieces, chapters, t = [], [], 0.0
    for j, idx in enumerate(order):
        m = bank[idx - 1]
        # A little more room than the Short: long-form viewers like the setup.
        start, end = max(0, m["start"] - 4), m["end"] + 3
        transcript = editor.transcribe_clip(m["src"], m["streamer"])
        piece = work / f"piece{j:02d}.mp4"
        try:
            dur = editor.render_piece(m["src"], piece, start, end, label=labels[j] if j < len(labels) else "",
                                      transcript=transcript, streamer=m["streamer"])
        except Exception as e:
            store.log("piece_failed", moment=m["id"], error=str(e)[:200])
            continue
        pieces.append(piece)
        chapters.append(f"{int(t // 60)}:{int(t % 60):02d} {labels[j] if j < len(labels) else m['what'][:40]}")
        t += dur
    if len(pieces) < 5:
        raise RuntimeError("Too many moments failed to render for a long video.")
    out = store.OUT / f"long-{stamp}.mp4"
    editor.join(pieces, out)
    tm = bank[min(max(int(plan.get("thumb_moment", order[0])), 1), len(bank)) - 1]
    thumb = editor.thumbnail(tm["src"], (tm["start"] + tm["end"]) / 2, plan.get("thumb_text", ""),
                             store.OUT / f"long-{stamp}.jpg")
    used = [bank[i - 1] for i in order]
    names = sorted({m["streamer"] for m in used})
    if chapters and not chapters[0].startswith("0:00"):
        chapters[0] = "0:00 " + chapters[0].split(" ", 1)[1]
    desc = (str(plan.get("description", "")).strip() + "\n\n" + "\n".join(chapters) + "\n\n"
            + "\n".join(_credit(n) for n in names))
    item = {"id": f"long-{stamp}", "kind": "long", "status": "ready", "created": store.now(),
            "streamer": ", ".join(names), "title": str(plan.get("title", ""))[:95] or "This week's best moments",
            "file": str(out), "thumb": str(thumb), "description": desc, "tags": (plan.get("tags") or [])[:15],
            "why": plan.get("why", ""), "seconds": round(t, 1), "moments": [m["id"] for m in used]}
    store.add(item)
    with store.locked(store.MOMENTS, []) as all_moments:
        for m in all_moments:
            if m["id"] in item["moments"]:
                m["in_long"] = item["id"]
    store.log("made_long", id=item["id"], title=item["title"], minutes=round(t / 60, 1), moments=len(pieces))
    return item


def in_background(fn, *args, announce=True):
    def go():
        try:
            res = fn(*args)
            items = res if isinstance(res, list) else [res]
            if announce and items:
                ask = "" if store.settings()["auto"] else " Say 'Crimson, show me the clip' to see it."
                notify(f"{len(items)} new video{'s' if len(items) > 1 else ''} ready: {items[0]['title']}.{ask}")
        except Exception as e:
            _busy["failed_at"] = time.time()
            store.log("make_failed", what=getattr(fn, "__name__", "?"), error=str(e)[:300])
            if announce:
                notify(f"Clipper: {str(e)[:150]}")
        finally:
            _running.discard(name)
    name = getattr(fn, "__name__", "?")
    with _lock:   # never two of the same job: ten analytics checkups at once froze the Mac on Dec 23 2026
        if _busy["making"] or name in _running:
            return False
        _running.add(name)
    threading.Thread(target=go, daemon=True).start()
    return True


# ---------------------------------------------------------------- posting
def mode():
    up = store.settings()["upload"]
    if up == "api" and youtube.ready():
        return "api"
    return "browser" if up == "browser" else "manual"


def publish(item_id):
    with _lock:
        if _busy["posting"]:
            raise RuntimeError("Already posting one.")
        _busy["posting"] = True
    try:
        item = next((i for i in store.queue() if i["id"] == item_id), None)
        if not item or item["status"] not in ("ready", "approved"):
            raise RuntimeError("That video isn't waiting to be posted.")
        store.update(item_id, status="posting")
        try:
            if mode() == "browser":
                from . import studio
                vid, link = studio.upload(item["file"], item["title"], item["description"], thumb=item.get("thumb"),
                                          on_step=lambda s: store.log("posting", id=item_id, step=s))
                store.update(item_id, status="posted", video_id=vid, link=link, posted_at=store.now())
                notify(f"Posted: {item['title']}")
                _campaign_submit(item, link)
            elif mode() == "api":
                vid, link = youtube.upload(item["file"], item["title"], item["description"], item.get("tags", []),
                                           thumb=item.get("thumb"),
                                           on_step=lambda s: store.log("posting", id=item_id, step=s))
                store.update(item_id, status="posted", video_id=vid, link=link, posted_at=store.now())
                notify(f"Posted: {item['title']}")
            else:
                folder = _hand_off(item)
                store.update(item_id, status="sent_manual", folder=str(folder), posted_at=store.now())
                notify(f"Time to post '{item['title']}'. It's in Movies/Crimson Clips; title and description are on your clipboard.")
        except Exception as e:
            store.update(item_id, status="failed", error=str(e)[:300])
            store.log("post_failed", id=item_id, error=str(e)[:300])
            notify(f"Posting failed: {str(e)[:120]}")
            raise
        store.log("posted", id=item_id, mode=mode())
        return item
    finally:
        _busy["posting"] = False


def _hand_off(item):
    """Manual mode: the video, thumbnail and text in ~/Movies/Crimson Clips/, YouTube Studio open."""
    store.MANUAL_DIR.mkdir(parents=True, exist_ok=True)
    safe = "".join(c for c in item["title"] if c.isalnum() or c in " -_!?'").strip()[:60] or item["id"]
    base = store.MANUAL_DIR / f"{time.strftime('%m-%d')} {safe}"
    shutil.copy2(item["file"], f"{base}.mp4")
    if item.get("thumb"):
        shutil.copy2(item["thumb"], f"{base}.jpg")
    text = f"{item['title']}\n\n{item['description']}\n\nTags: {', '.join(item.get('tags', []))}\n"
    Path(f"{base}.txt").write_text(text, encoding="utf-8")
    subprocess.run(["pbcopy"], input=f"{item['title']}\n\n{item['description']}", text=True, timeout=10)
    subprocess.Popen(["open", "-R", f"{base}.mp4"])
    subprocess.Popen(["open", "https://studio.youtube.com"])
    return store.MANUAL_DIR


def _campaign_submit(item, link):
    """Clipping campaigns pay per view but only take links submitted within 30 minutes of posting."""
    cfg = store.settings()["streamers"].get(item.get("streamer"), {}).get("whop")
    if not cfg or not link:
        return
    from . import whop
    for attempt in range(2):
        try:
            r = whop.submit(link, cfg)
            store.update(item["id"], whop="submitted" if r["ok"] else "unconfirmed", whop_note=r.get("note", "")[:200])
            if not r["ok"]:
                notify(f"Check Whop: I submitted '{item['title']}' but couldn't confirm it.")
            return
        except Exception as e:
            store.log("whop_submit_failed", id=item["id"], attempt=attempt + 1, error=str(e)[:300])
            err = str(e)
    store.update(item["id"], whop="failed", whop_note=err[:200])
    notify(f"Whop submit failed for '{item['title']}' (30-minute window): {err[:100]}")


def publish_in_background(item_id):
    threading.Thread(target=lambda: _quiet(publish, item_id), daemon=True).start()


# ---------------------------------------------------------------- your OK
def waiting(kind=None):
    return store.first("ready", kind)


def find(item_id, statuses=("ready",)):
    """A queue item by its id, or by the end of it ("1" or "141411-1" for 20261208-141411-1)."""
    item_id = str(item_id).strip()
    items = [i for i in store.queue() if i["status"] in statuses]
    exact = [i for i in items if i["id"] == item_id]
    ends = [i for i in items if i["id"].endswith(item_id) and i["id"][-len(item_id) - 1:-len(item_id)] in ("-", "")]
    if exact or len(ends) == 1:
        return (exact or ends)[0]
    if len(ends) > 1:
        raise ValueError(f"'{item_id}' matches {len(ends)} clips; use the full id from 'crimson clips list'.")
    return None


def show(kind=None, item_id=None):
    item = (find(item_id, ("ready", "approved")) if item_id
            else waiting(kind) or store.first("approved", kind))
    if item:
        subprocess.Popen(["open", "-a", "QuickTime Player", item["file"]])
    return item


def post_now(now=False):
    """Should an approval go out right away?"""
    return now or bool(store.settings().get("post_on_approve"))


def approve(now=False, kind=None, item_id=None, background=True):
    item = find(item_id) if item_id else waiting(kind)
    if not item:
        return None
    store.update(item["id"], status="approved", approved_at=store.now())
    store.log("approved", id=item["id"], now=now)
    if background and post_now(now):
        publish_in_background(item["id"])
    return item


def reject(kind=None, item_id=None):
    item = find(item_id, ("ready", "approved")) if item_id else waiting(kind)
    if not item:
        return None
    store.update(item["id"], status="rejected")
    store.log("rejected", id=item["id"])
    return item


# ---------------------------------------------------------------- the schedule
def _posted_today(kind):
    today = time.strftime("%Y-%m-%d")
    return [i for i in store.queue() if i.get("kind") == kind and i["status"] in ("posted", "sent_manual")
            and i.get("posted_at", "").startswith(today)]


def _last_post_age_h():
    times = [i["posted_at"] for i in store.queue() if i.get("posted_at") and i.get("kind") == "short"]
    return store.age_days(max(times)) * 24 if times else 99


def _long_this_week():
    return [i for i in store.queue() if i.get("kind") == "long" and store.age_days(i["created"]) < 6
            and i["status"] not in ("rejected", "failed")]


def cleanup():
    """Downloads older than 9 days and finished files of posted videos older than 14 days."""
    for f in store.SRC.glob("*"):
        if time.time() - f.stat().st_mtime > 9 * 86400:
            f.unlink(missing_ok=True)
    done = {i["file"] for i in store.queue() if i["status"] in ("posted", "sent_manual", "rejected")
            and store.age_days(i.get("posted_at") or i["created"]) > 14}
    for f in done:
        Path(f).unlink(missing_ok=True)
    for d in store.WORK.glob("*"):
        if d.is_dir() and time.time() - d.stat().st_mtime > 3 * 86400:
            shutil.rmtree(d, ignore_errors=True)


def _stay_awake():
    """3-6 AM: hold off idle sleep (the Mac wakes at 3:55 via pmset) through the 4 AM checkup and 5:30 posts."""
    now = datetime.now()
    if not 3 <= now.hour < 6 or time.time() < _busy.get("awake_until", 0):
        return
    secs = int((now.replace(hour=6, minute=10, second=0) - now).total_seconds())
    subprocess.Popen(["caffeinate", "-i", "-s", "-t", str(secs)])
    _busy["awake_until"] = time.time() + secs
    store.log("staying_awake", until="06:10")


def tick():
    s = store.settings()
    if not s["enabled"]:
        return "paused"
    _stay_awake()
    _quiet(cleanup)
    if not _busy["making"]:
        if scout.due() and in_background(scout.scan, announce=False):
            return "scouting"
        if learn.stats_due() and in_background(learn.checkup, announce=False):   # twice a week: analytics, then the review
            return "checkup"

    q = store.queue()
    cooling = time.time() - _busy["failed_at"] < 900   # a dry stream is common now (re-mining): retry soon
    shorts_ready = [i for i in q if i.get("kind") == "short" and i["status"] in ("ready", "approved")
                    and i.get("qa_pass", True)]   # backups that failed the last check don't count as stock
    now = datetime.now()
    long_time = (s["long_per_week"] > 0 and now.weekday() == s["long_day"] and now.hour >= max(0, s["long_hour"] - 4))
    if not _busy["making"] and not cooling and not _running:   # one heavy job at a time (posting still goes ahead)
        if long_time and not _long_this_week():
            in_background(make_long)
        elif len(shorts_ready) < max(s["shorts_per_day"], s.get("stock", 6)):   # keep a few days' worth ready
            in_background(make_shorts)

    if _busy["posting"]:
        return "posting"
    pick = lambda kind: next((i for i in q if i.get("kind") == kind and (i["status"] == "approved"
                              or (s["auto"] and i["status"] == "ready"))), None)
    # The long video at its hour on its day.
    nxt = pick("long")
    if nxt and long_time and now.hour >= s["long_hour"] and not _posted_today("long"):
        publish_in_background(nxt["id"])
        return f"posting {nxt['id']}"
    # Shorts: the morning batch (user's choice: every day at 5:30 AM, at least shorts_per_day of them).
    # If fewer were ready at 5:30, the rest go out as soon as they're made.
    hh, mm = (int(x) for x in s.get("post_time", "05:30").split(":"))
    # Only posts from post_time on count: one that went up after midnight belongs to the night before.
    since = now.strftime("%Y-%m-%dT") + f"{hh:02d}:{mm:02d}"
    left = s["shorts_per_day"] - sum(i["posted_at"] >= since for i in _posted_today("short"))
    if (now.hour, now.minute) >= (hh, mm) and left > 0 and not _busy["batch"] and _next_short(q, s):
        threading.Thread(target=lambda: _quiet(_post_batch, left), daemon=True).start()
        return f"posting {left}"
    return "ok"


def _next_short(q, s):
    """Approved first (oldest first), then, in auto mode, the best-scored ready clip."""
    shorts = [i for i in q if i.get("kind") == "short"]
    only = s.get("only_streamer") or {}   # e.g. {"date": "2026-12-10", "streamer": "TJR"}: that morning, just them
    if only.get("date") == time.strftime("%Y-%m-%d"):
        shorts = [i for i in shorts if i.get("streamer") == only.get("streamer")]
    approved = [i for i in shorts if i["status"] == "approved"]
    if approved:
        return approved[0]
    ready = [i for i in shorts if i["status"] == "ready"] if s["auto"] else []
    # Clips that passed the last check first, best score first; backups only when nothing else is ready.
    # A tie goes to the one the check liked best.
    def rank(i):
        qa = i.get("qa") or {}
        return (bool(i.get("qa_pass", True)), float(i.get("score") or 0),
                sum(int(qa.get(k) or 0) for k in ("first_second", "hook", "payoff")))
    return max(ready, key=rank, default=None)


def _post_batch(n):
    _busy["batch"] = True
    try:
        for _ in range(n):
            nxt = _next_short(store.queue(), store.settings())
            if not nxt:
                break
            _quiet(publish, nxt["id"])   # one failed upload (marked failed, you're notified) doesn't stop the rest
    finally:
        _busy["batch"] = False


def run_forever(every=300):
    """The server starts this in a thread. Every minute around the early-morning jobs, else every 5."""
    time.sleep(120)
    while True:
        try:
            tick()
        except Exception as e:
            store.log("tick_failed", error=str(e)[:300])
        h = datetime.now().hour
        time.sleep(60 if 2 <= h < 7 else every)


# ---------------------------------------------------------------- for Crimson to say
def status():
    s = store.settings()
    q = store.queue()
    done = [i for i in q if i["status"] in ("posted", "sent_manual")]
    ready = [i for i in q if i["status"] == "ready"]
    approved = [i for i in q if i["status"] == "approved"]
    pb, tr = store.read(store.PLAYBOOK, {}), store.read(store.TRENDS, {})
    hh, mm = (int(x) for x in s.get("post_time", "05:30").split(":"))
    hrs = f"{hh % 12 or 12}:{mm:02d} {'AM' if hh < 12 else 'PM'} every morning"
    parts = [
        "Clipper bot is " + ("paused" if not s["enabled"] else "on") + ", "
        + ("posting on its own" if s["auto"] else "asking before each post")
        + f", {s['shorts_per_day']} Shorts a day at {hrs} and {s['long_per_week']} long video a week.",
        "Streamers: " + ", ".join(store.streamers()) + ".",
        "Uploads through the YouTube API." if mode() == "api" else
        "Uploads itself through YouTube Studio in its own Chrome window, public right away." if mode() == "browser" else
        "MANUAL upload mode: at posting time the video lands in Movies/Crimson Clips with its title and description "
        "on the clipboard, and he uploads it in YouTube Studio" + ("" if youtube.ready() else " (YouTube isn't connected)") + ".",
        f"Posted today: {len(_posted_today('short'))} Shorts. Posted in total: {len(done)}.",
    ]
    if ready:
        parts.append(f"Waiting for his OK: {len(ready)}, newest '{ready[0]['title']}' ({ready[0]['kind']}, {ready[0]['seconds']}s).")
    if approved:
        parts.append(f"Approved and queued: {len(approved)}.")
    if _busy["making"]:
        parts.append(f"Right now: {_busy['what']}.")
    if tr.get("summary"):
        parts.append(f"Trending this week: {tr['summary']}")
    if pb.get("summary"):
        parts.append(f"Last weekly review: {pb['summary']}")
    if not s["channel_url"] and not youtube.ready():
        parts.append("His channel link isn't set, so it can't read its own views yet (crimson clips channel <url>).")
    return " ".join(parts)
