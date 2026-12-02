"""The Reels bot: make_reel() -> queue -> (your OK, or auto) -> publish() at your best hours.

Manual mode (automatic while Instagram isn't connected): instead of publishing, send_to_phone() puts the
reel in the Photos album "Crimson Reels" with its caption, so he posts it from the Instagram app in seconds.

tick() is called every few minutes by the Crimson server. It:
  - renews the Instagram token every 20 days and re-reads your stats once a day
  - keeps one reel ready ahead (made in the background)
  - posts when a posting hour has come and today's quota isn't met: approved reels always,
    ready ones too when auto is on. Never two posts within min_gap_hours.
"""
import subprocess
import threading
import time
from datetime import datetime

from . import director, editor, graph, insights, library, store

_busy = {"making": False, "posting": False}
_lock = threading.Lock()


def notify(text):
    """A Mac notification banner."""
    safe = text.replace('"', "'")[:200]
    subprocess.run(["osascript", "-e", f'display notification "{safe}" with title "Crimson Reels"'],
                   capture_output=True, timeout=10)


# ---------------------------------------------------------------- making a reel
def make_reel():
    """Pick, export, edit and queue one reel. Returns the queued item, or raises."""
    with _lock:
        if _busy["making"]:
            raise RuntimeError("Already making one.")
        _busy["making"] = True
    try:
        return _make()
    finally:
        _busy["making"] = False


def _make():
    stamp = time.strftime("%Y%m%d-%H%M%S")
    work = store.WORK / stamp
    work.mkdir(parents=True, exist_ok=True)
    store.log("make_start", id=stamp)

    pool = library.candidates(16)
    if not pool:
        raise RuntimeError("No unused videos left in the camera roll.")
    picks = director.shortlist(editor.thumb_sheet(pool, work / "choices.jpg"), pool, n=2)
    if not picks:  # mark them seen so the next run looks at other videos
        for c in pool:
            _remember_skip(c["uuid"])
        store.log("make_nothing_good", looked_at=len(pool))
        raise RuntimeError("Nothing in this batch looked worth posting. I'll look at others next time.")

    clips = []
    for i, c in enumerate(picks):
        src = library.export(c["uuid"])
        info = editor.probe(src)
        clips.append({**c, "src": src, "duration": info["duration"],
                      "sheet": editor.frame_sheet(src, info["duration"], work / f"video{i + 1}.jpg"),
                      "transcript": editor.transcribe(src),
                      "meta": f"{c['date'][:10]}, {c['orientation']}{', ' + c['place'] if c['place'] else ''}"})
    plan = director.plan_edit(clips)
    pick = plan.get("pick")
    if not isinstance(pick, int) or not 1 <= pick <= len(clips):
        for c in clips:
            _remember_skip(c["uuid"])
        raise RuntimeError(f"Claude passed on these: {plan.get('why', '')}")
    clip = clips[pick - 1]

    out = store.OUT / f"{stamp}.mp4"
    cut = editor.render(clip["src"], out, float(plan.get("start", 0)), float(plan.get("end", 15)),
                        hook=str(plan.get("hook", ""))[:80], transcript=clip["transcript"],
                        captions=bool(plan.get("captions")))
    tags = " ".join("#" + str(t).lstrip("#").replace(" ", "") for t in (plan.get("hashtags") or [])[:6])
    item = {
        "id": stamp, "uuid": clip["uuid"], "status": "ready", "created": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "title": str(plan.get("title", ""))[:60] or "Reel", "file": str(out),
        "caption": (str(plan.get("caption", "")).strip() + ("\n\n" + tags if tags else ""))[:2200],
        "hook": plan.get("hook", ""), "captions": bool(plan.get("captions")), "why": plan.get("why", ""),
        "video_date": clip["date"], **cut,
    }
    with store.locked() as q:
        q.append(item)
    store.log("made", id=stamp, title=item["title"], seconds=item["seconds"])
    return item


def _remember_skip(uuid):
    """Claude turned it down: keep it out of future picks."""
    with store.locked() as q:
        q.append({"id": f"skip-{uuid[:8]}-{int(time.time())}", "uuid": uuid, "status": "skipped",
                  "created": time.strftime("%Y-%m-%dT%H:%M:%S")})


def make_in_background(announce=True):
    def go():
        try:
            item = make_reel()
            if announce:
                ask = "" if store.settings()["auto"] else " Say 'Crimson, show me the reel' to see it."
                notify(f"New reel ready: {item['title']}.{ask}")
        except Exception as e:
            _busy["failed_at"] = time.time()
            store.log("make_failed", error=str(e)[:300])
            if announce:
                notify(f"Couldn't make a reel: {str(e)[:120]}")
    if _busy["making"]:
        return False
    threading.Thread(target=go, daemon=True).start()
    return True


# ---------------------------------------------------------------- posting
def publish(item_id):
    with _lock:
        if _busy["posting"]:
            raise RuntimeError("Already posting one.")
        _busy["posting"] = True
    try:
        item = next((i for i in store.queue() if i["id"] == item_id), None)
        if not item or item["status"] not in ("ready", "approved"):
            raise RuntimeError("That reel isn't waiting to be posted.")
        store.update(item_id, status="posting")
        try:
            mid, link = graph.publish_reel(item["file"], item["caption"],
                                           on_step=lambda s: store.log("posting", id=item_id, step=s))
        except Exception as e:
            store.update(item_id, status="failed", error=str(e)[:300])
            store.log("post_failed", id=item_id, error=str(e)[:300])
            notify(f"Posting failed: {str(e)[:120]}")
            raise
        store.update(item_id, status="posted", media_id=mid, permalink=link,
                     posted_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
        store.log("posted", id=item_id, media_id=mid, link=link)
        notify(f"Posted: {item['title']}")
        return link
    finally:
        _busy["posting"] = False


def manual():
    """True while Instagram isn't connected: reels go to his phone instead of being published."""
    return not graph.ready()


def send_to_phone(item_id, reason="approved"):
    item = next((i for i in store.queue() if i["id"] == item_id), None)
    if not item or item["status"] not in ("ready", "approved"):
        return None
    store.update(item_id, status="sending")  # so the scheduler never sends the same reel twice
    try:
        puid = library.send_to_phone(item["file"], item["caption"])
    except Exception as e:
        store.update(item_id, status="approved")  # the scheduler tries again at the next posting hour
        store.log("phone_failed", id=item_id, error=str(e)[:300])
        subprocess.Popen(["open", "-R", item["file"]])  # show it in Finder so he can AirDrop it instead
        notify(f"Couldn't add it to Photos, so I opened it in Finder. {str(e)[:80]}")
        raise
    store.update(item_id, status="sent_to_phone", photos_uuid=puid, posted_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    store.log("sent_to_phone", id=item_id, reason=reason)
    notify(f"'{item['title']}' is in your Crimson Reels album with its caption. Time to post it.")
    return item


def publish_in_background(item_id):
    threading.Thread(target=lambda: _quiet(publish, item_id), daemon=True).start()


def _quiet(fn, *args):
    try:
        return fn(*args)
    except Exception:
        return None


# ---------------------------------------------------------------- your OK
def waiting():
    return store.newest("ready")


def show():
    item = waiting() or store.newest("approved")
    if not item:
        return None
    subprocess.Popen(["open", "-a", "QuickTime Player", item["file"]])
    return item


def approve(now=False, wait=False):
    item = waiting()
    if not item:
        return None
    store.update(item["id"], status="approved", approved_at=time.strftime("%Y-%m-%dT%H:%M:%S"))
    store.log("approved", id=item["id"], now=now)
    if manual():  # not connected: it goes to his phone right away, whatever the time
        if wait:
            send_to_phone(item["id"])
        else:
            threading.Thread(target=lambda: _quiet(send_to_phone, item["id"]), daemon=True).start()
    elif now:
        publish_in_background(item["id"])
    return item


def reject(remake=True):
    item = waiting()
    if not item:
        return None
    store.update(item["id"], status="rejected")
    store.log("rejected", id=item["id"])
    if remake:
        make_in_background()
    return item


# ---------------------------------------------------------------- the schedule
def _today_posts():
    today = time.strftime("%Y-%m-%d")
    return [i for i in store.queue() if i["status"] in ("posted", "sent_to_phone")
            and i.get("posted_at", "").startswith(today)]


def _last_post_age_h():
    times = [i["posted_at"] for i in store.queue() if i.get("posted_at")]
    if not times:
        return 99
    return (time.time() - time.mktime(time.strptime(max(times), "%Y-%m-%dT%H:%M:%S"))) / 3600


def hours():
    s = store.settings()
    if s["hours"]:
        return s["hours"]
    posts = store.read(store.INSIGHTS, {}).get("posts", [])
    return insights.best_hours(insights.score(posts), s["per_day"])


def tick():
    s = store.settings()
    if not s["enabled"]:
        return "paused"
    if graph.ready():
        _quiet(graph.refresh_token)
        if insights.due():
            _quiet(insights.sync)
    _quiet(library.cleanup)

    q = store.queue()
    ready = [i for i in q if i["status"] == "ready"]
    approved = [i for i in q if i["status"] == "approved"]
    # Keep one reel ahead; in approval mode don't pile up more than two waiting for you.
    cooling = time.time() - _busy.get("failed_at", 0) < 3600  # after a failure, wait an hour before retrying
    if not _busy["making"] and not cooling and len(approved) + (len(ready) if s["auto"] else 0) < 1 and len(ready) < 2:
        make_in_background(announce=True)

    due = sum(1 for h in hours() if datetime.now().hour >= h)
    if len(_today_posts()) < min(due, s["per_day"]) and _last_post_age_h() >= s["min_gap_hours"]:
        nxt = approved[0] if approved else (ready[0] if s["auto"] and ready else None)
        if nxt and manual():  # auto mode without Instagram: send it to his phone at the posting hour
            threading.Thread(target=lambda: _quiet(send_to_phone, nxt["id"], "posting time"), daemon=True).start()
            return f"sent {nxt['id']} to phone"
        if nxt and not _busy["posting"]:
            publish_in_background(nxt["id"])
            return f"posting {nxt['id']}"
    return "ok"


def run_forever(every=300):
    """The server starts this in a thread."""
    time.sleep(90)
    while True:
        try:
            tick()
        except Exception as e:
            store.log("tick_failed", error=str(e)[:300])
        time.sleep(every)


# ---------------------------------------------------------------- for Crimson to say
def status():
    s = store.settings()
    q = store.queue()
    posted = [i for i in q if i["status"] in ("posted", "sent_to_phone")]
    ready, approved = waiting(), [i for i in q if i["status"] == "approved"]
    prof = store.read(store.PROFILE, {})
    parts = [
        "Reels bot is " + ("paused" if not s["enabled"] else "on") + ", "
        + ("posting on its own" if s["auto"] else "asking before each post") + f", {s['per_day']} a day at "
        + ", ".join(f"{h % 12 or 12}{'am' if h < 12 else 'pm'}" for h in hours()) + ".",
        "Instagram connected." if graph.ready() else ("Instagram isn't connected yet (Meta's security hold), so it's in "
        "MANUAL MODE: approved reels go to the 'Crimson Reels' album in Photos with the caption, for him to post from his phone."),
        f"Posted today: {len(_today_posts())}. Posted in total: {len(posted)}.",
    ]
    if ready:
        parts.append(f"Waiting for his OK: '{ready['title']}' ({ready['seconds']}s). Caption: {ready['caption'][:200]}")
    if approved:
        parts.append(f"Approved and queued: {len(approved)}.")
    if _busy["making"]:
        parts.append("Making a new reel right now.")
    if posted:
        last = posted[-1]
        parts.append(f"Last post: '{last['title']}' at {last['posted_at']}.")
    if prof.get("summary"):
        parts.append(f"What works on the account: {prof['summary']}")
    return " ".join(parts)
