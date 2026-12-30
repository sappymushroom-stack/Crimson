"""The schedule: tick() runs every few minutes inside the Crimson server.

  every tick   read replies, answer them (and book video meetings), send at most one new email, build one website: owners who
               said yes or booked a meeting first, then everyone who has been contacted; email the pictures after a yes
  once a day   find businesses in the next area, write drafts, and at report_hour write the daily report
"""
import re
import subprocess
import threading
import time
from datetime import datetime

from crimson import ads

from . import claude, finder, look, mail, maker, meet, store, writer

MAX_LOOKS = 25     # websites it looks at in one go to fill the day's emails (most turn out to be fine)
_down = {"until": 0}   # Claude is down: no website building before this time
MAX_ANSWERS = 5   # after this many automatic answers to one owner, he takes over


def notify(text):
    subprocess.run(["osascript", "-e", "on run a", "-e", 'display notification (item 1 of a) with title "Crimson Leads"',
                    "-e", "end run", text[:200]], capture_output=True, timeout=10)


def _ours(x, *kinds):
    return [h for h in x["history"] if h["who"] == "us" and h.get("kind") in kinds]


def _cold_sent():
    return [h["at"] for x in store.leads() for h in _ours(x, "first", "followup")]


def cap():
    """New emails allowed today: 10, then 5 more each week, up to per_day. A mailbox that starts with a burst gets flagged."""
    sent = _cold_sent()
    weeks = int(store.age_days(min(sent)) // 7) if sent else 0
    return min(store.settings()["per_day"], 10 + 5 * weeks)


def _fits(x):
    """Is there something to sell them? A business whose website is fine waits until ads are on."""
    return bool(x["issues"]) or not x["website"] or ads.is_on()


# ---------------------------------------------------------------- writing
def write_drafts(limit=None):
    """Follow-ups that are due, then first emails, until a day's worth is waiting."""
    s, made = store.settings(), 0
    waiting = [x for x in store.leads() if x.get("draft") and x["draft"]["kind"] in ("first", "followup")]
    room = (limit or cap()) - len(waiting)
    due = [x for x in store.leads("sent") if not x.get("draft") and not _ours(x, "followup")
           and x["history"] and store.age_days(x["history"][-1]["at"]) >= s["followup_days"]]
    fresh = sorted((x for x in store.leads("new") if not x.get("draft") and not x.get("sending") and x.get("tries", 0) < 3
                    and (x["website"] or x.get("looked")) and (_fits(x) or not x.get("reviewed"))),
                   key=lambda x: (-len(x["issues"]), x["id"]))
    looks = 0
    for x in due + fresh:
        if made >= room or looks >= MAX_LOOKS:
            break
        if store.is_blocked(x):
            continue
        try:
            if x["status"] == "new" and not x.get("reviewed"):   # see their site with its own eyes first
                looks += 1
                if not look.review(x) and not (ads.is_on() and store.get(x["id"])["status"] == "new"):
                    continue
                x = store.get(x["id"])
            draft = writer.followup(x) if x["status"] == "sent" else writer.first(x)
        except Exception as e:
            store.log("draft_failed", id=x["id"], error=str(e)[:200])
            if isinstance(e, claude.ClaudeDown):   # nothing wrong with this business, so don't count it against them
                notify(f"Claude can't answer, so no emails were written: {str(e)[:110]}")
                break
            store.update(x["id"], tries=x.get("tries", 0) + 1)
            continue
        with store.locked() as all_leads:   # only if they didn't answer while Claude was writing
            for y in all_leads:
                if y["id"] == x["id"] and y["status"] == x["status"]:
                    y["draft"] = draft
                    if s["build_ahead"]:   # the preview gets built before this email may go out
                        y["job"] = {"website": "todo", **(y.get("job") or {})}
                    made += 1
    return made


def rewrite():
    """The waiting first emails and today's call lines, written again (after the offer changed). A failure keeps the old one."""
    n, ahead = 0, store.settings()["build_ahead"]
    calls = [x for x in store.leads("call") if x.get("listed") == store.today()]
    lines = writer.call_openers(calls) if calls else {}
    for x in calls:
        store.update(x["id"], opener=lines.get(x["id"], x.get("opener", "")), **({"job": {"website": "todo", **(x.get("job") or {})}} if ahead else {}))
    for x in store.leads("new"):
        if (x.get("draft") or {}).get("kind") == "first":
            store.update(x["id"], draft=writer.first(x), **({"job": {"website": "todo", **(x.get("job") or {})}} if ahead else {}))
            n += 1
    return n


# ---------------------------------------------------------------- replies
def answer_replies():
    for x in store.leads():
        if not x.get("unread"):
            continue
        try:
            d = writer.read(x)
        except Exception as e:
            store.log("read_failed", id=x["id"], error=str(e)[:200])
            if not x.get("told"):
                notify(f"{x['name']} wrote back and I couldn't work out the answer. Have a look.")
                store.update(x["id"], told=True)
            continue
        meaning, change = d["meaning"], {"unread": False, "told": False, "needs_him": d.get("needs_him") or ""}
        if "ad" in d["wants"] and not ads.is_on():   # noted for later (crimson ads status), nothing is built
            change["asked_ads"] = True
            d["wants"].remove("ad")
            if meaning == "yes" and not d["wants"]:
                meaning = "maybe"
        if meaning == "stop":
            store.block(x, "asked to stop")
            change.update(status="optout", draft=None)
        elif meaning == "no":
            change["status"] = "no" if x["status"] != "won" else "won"
        elif meaning == "yes":
            change["status"] = "won"
            job = dict(x.get("job") or {})
            for w in d["wants"] or ["website"]:
                job.setdefault(w, "todo")
            change["job"] = job
        elif meaning == "changes":
            change.update(_change_request(x, d.get("changes") or d.get("summary") or ""))
        elif meaning == "approve":
            change.update(approved=store.now(), needs_him=change["needs_him"] or
                          f"They want to keep the website. Collect {_price()}, then: crimson leads publish {x['id']}")
        elif meaning == "call":
            change["needs_him"] = change["needs_him"] or "They'd like a phone call."
        s = store.settings()
        extra, files = "", []
        if meaning not in ("stop", "no"):
            if meaning not in ("changes", "approve") and d.get("changes") and (x.get("job") or {}).get("website") == "ready":
                change.update(_change_request(x, d["changes"], by="details"))   # e.g. "yes, and we're open 9 to 5"
            extra, files = _meeting(x, d, change)
            if meaning == "meet" and x["status"] == "no":
                change["status"] = "replied"   # they changed their mind
        elif x.get("meeting") and not x["meeting"].get("over"):
            change.update(meeting=None, needs_him=f"They're out. Take the meeting off your calendar ({x['meeting']['said']}).")
        if (d.get("reply") or extra) and meaning != "stop":
            reply = {"kind": "reply", "subject": _re(x), "body": "\n\n".join(t for t in (d.get("reply"), extra) if t), "files": files}
            auto = s["auto_reply"] and len(_ours(x, "reply")) < MAX_ANSWERS
            change["draft" if auto else "suggested"] = reply
            if not auto:
                change["needs_him"] = change["needs_him"] or "Answer them yourself (a suggested reply is saved)."
        with store.locked() as all_leads:
            for y in all_leads:
                if y["id"] == x["id"] and y["status"] != "optout" and y["history"][-1] == x["history"][-1]:
                    y.update(change)
                    y["history"].append({"at": store.now(), "who": "note", "text": f"{meaning}: {d.get('summary', '')}"})
        store.log("understood", id=x["id"], name=x["name"], meaning=meaning)
        if change.get("meeting"):
            notify(f"Video meeting booked with {x['name']}: {meet.mine({**x, **change})}. See their site first: crimson leads open {x['id']}")
        elif meaning in ("yes", "call", "approve") or change["needs_him"]:
            notify(f"{x['name']}: {d.get('summary') or meaning}")


def _meeting(x, d, change):
    """Books, moves or calls off the video meeting. Adds to `change`; returns what the reply must also say, and files."""
    if d.get("cancel_meeting") is True and x.get("meeting"):
        change["meeting"] = None
        change["needs_him"] = change["needs_him"] or f"They called off the meeting ({x['meeting']['said']}). Take it off your calendar."
        return "", []
    if d["meaning"] == "meet" or d.get("meet_at"):   # make sure there's something to show
        change["job"] = {"website": "todo", **(x.get("job") or {}), **(change.get("job") or {})}
    if not d.get("meet_at"):
        return "", []
    t = meet.pick(x, d["meet_at"])
    if not t:
        free, days = meet.open_times(x), {}
        for f in free:
            if f.hour >= 10:
                days.setdefault(f.date(), f)
        two = [meet.say(f, meet.zone(x)) for f in list(days.values())[:2]]
        if not two:
            change["needs_him"] = change["needs_him"] or "They want a video meeting, but no open time fits. Suggest one."
            return "I'll get back to you with a time that works.", []
        return "I can't do that exact time, sorry. Would " + " or ".join(two) + " work instead?", []
    if x.get("meeting") and meet.start_of(x) == t:
        return f"We're still on for {x['meeting']['said']}.", []
    change["meeting"], text, files = meet.book(x, t)
    if x.get("meeting") and x["meeting"].get("on_calendar"):
        change["needs_him"] = change["needs_him"] or f"They moved the meeting. Delete the old one from your calendar ({x['meeting']['said']})."
    elif not change["meeting"]["on_calendar"]:
        change["needs_him"] = change["needs_him"] or f"Put the meeting on your calendar yourself: {meet.mine({**x, **change})}."
    return text, files


def meetings_soon():
    """A nudge 20 minutes before a meeting, and afterwards a question about how it went."""
    for x in store.leads():
        m = x.get("meeting")
        if not m or x["status"] in ("optout", "no"):
            continue
        mins = (meet.start_of(x) - datetime.now().astimezone()).total_seconds() / 60
        if 0 < mins <= 20 and not m.get("nudged"):
            store.update(x["id"], meeting={**m, "nudged": True})
            notify(f"Video meeting with {x['name']} in {int(mins)} minutes. Their site: crimson leads open {x['id']}. Room: {meet.link()}")
        elif mins < -45 and not m.get("over"):
            store.update(x["id"], meeting={**m, "over": True},
                         needs_him=f"How did the video meeting go? crimson leads called {x['id']} yes (or no) \"what they said\"")


def _change_request(x, text, by="owner"):
    """Changes the client wants on their site. The bot makes up to maker.MAX_ROUNDS rounds itself; then he decides."""
    changes = list(x.get("changes") or []) + [{"at": store.now(), "by": by, "text": str(text)[:3000]}]
    rounds = len({c["at"][:10] for c in changes if c.get("by") == "owner"})
    out = {"changes": changes}
    if by != "owner" or rounds <= maker.MAX_ROUNDS:
        out["job"] = {**(x.get("job") or {}), "website": "change"}
    else:
        out["needs_him"] = (f"They've asked for changes {rounds} times. To make these too: crimson leads build {x['id']}")
    return out


def _re(x):
    subj = next((h["subject"] for h in x["history"] if h.get("subject")), "")
    if not subj:   # we only ever talked on the phone
        return f"Your website, {x['name']}"
    return subj if subj.lower().startswith("re:") else "Re: " + subj


def built(x):
    return (x.get("job") or {}).get("website") == "ready" and (maker.folder(x) / "index.html").exists()


# ---------------------------------------------------------------- sending
def _bouncing():
    recent = [x for x in store.leads() if _ours(x, "first") and store.age_days(_ours(x, "first")[0]["at"]) < 7]
    dead = sum(bool(x.get("bounced")) for x in recent)
    return dead >= 3 and dead > 0.08 * len(recent)


def send_next():
    """Answers to owners go right away; one new email per tick, in office hours, so it looks and is unhurried."""
    s = store.settings()
    if not s["sending"] or mail.missing():
        return
    with store.only_one("send") as mine:
        if not mine:
            return
        try:
            for x in store.leads():
                if (x.get("draft") or {}).get("kind") in ("reply", "delivery"):
                    mail.send(x["id"])
            now = datetime.now()
            if now.weekday() > 4 or not s["hours"][0] <= now.hour < s["hours"][1]:
                return
            if sum(at.startswith(store.today()) for at in _cold_sent()) >= cap():
                return
            if _bouncing():
                store.set_setting(sending=False)
                notify("Too many emails bounced, so I stopped sending. Say 'leads status' for details.")
                return
            nxt = next((x for x in store.leads("sent", "new") if x.get("draft") and (x["status"] == "sent" or not s["build_ahead"] or built(x))), None)
            if nxt:
                mail.send(nxt["id"])
        except Exception as e:   # wrong password, limit reached, server down: stop rather than hammer it
            store.log("send_failed", error=str(e)[:300])
            fails = s.get("send_fails", 0) + 1
            store.set_setting(send_fails=fails)
            if fails >= 3:
                store.set_setting(sending=False, send_fails=0)
                notify(f"Email stopped working, so I turned sending off: {str(e)[:110]}")
        else:
            if s.get("send_fails"):
                store.set_setting(send_fails=0)


# ---------------------------------------------------------------- building for clients
def build_next():
    """One website per tick: owners who said yes, then booked meetings (soonest first), then previews for
    the waiting first emails, then the call list. Returns True if it worked on one."""
    if time.time() < _down["until"]:
        return
    order = lambda x: (x["status"] != "won", (x.get("meeting") or {}).get("at") or "9", x["status"] == "call", int(x["id"]))
    for x in sorted(store.leads("won", "replied", "sent", "new", "call"), key=order):
        if x["status"] == "new" and not x.get("draft"):
            continue
        for what, state in (x.get("job") or {}).items():
            if state not in ("todo", "change") or (x["status"] == "call" and x.get("bounced")):
                continue
            tries = x.get(f"{what}_tries", 0) + 1
            try:
                if what == "website":
                    maker.revise(x) if state == "change" else maker.website(x)
                    done = "ready"
                    text = (f"{x['name']}'s changes are made. Look, then send them: crimson leads deliver {x['id']}"
                            if state == "change" else f"The website for {x['name']} is ready to look at.")
                else:
                    made = ads.video(x["id"], finder.facts(x))
                    done = "ready" if made else "prompt"
                    text = (f"The video ad for {x['name']} is ready to watch." if made else
                            f"The ad prompt for {x['name']} is written, but ads are off, so no video yet.")
            except claude.ClaudeDown as e:   # try again later; it doesn't count as a failed build
                _down["until"] = time.time() + 1800
                store.log("claude_down", id=x["id"], error=str(e)[:200])
                notify(f"Claude can't answer, so {x['name']}'s website is waiting: {str(e)[:100]}")
                return
            except Exception as e:
                store.log("build_failed", id=x["id"], what=what, error=str(e)[:300])
                done, text = ("failed" if tries >= 3 else state), f"Building the {what} for {x['name']} failed: {str(e)[:100]}"
            now = store.get(x["id"])
            job = {**(now.get("job") or {}), what: done}
            store.update(x["id"], job=job, note=text, **{f"{what}_tries": 0 if done == "ready" else tries},
                         **({"ready_at": store.now()} if done == "ready" and what == "website" else {}),
                         **({"draft": None, "tries": 3} if done == "failed" and now["status"] == "new" else {}))   # nothing to show: no email
            if done != "todo" and (now["status"] == "won" or now.get("meeting")):   # the rest are in the report
                notify(text)
            return True


def build_some(most=3):
    """A few websites, one after another (each takes a minute or two)."""
    n = 0
    while n < most and build_next():
        n += 1
    return n


def deliver_ready():
    """After a yes, email the owner pictures of their site (and again after changes), if it passes a last look."""
    s = store.settings()
    if not (s["auto_deliver"] and s["auto_reply"] and s["sending"]) or mail.missing() or time.time() < _down["until"]:
        return
    for x in store.leads("won"):
        ready = x.get("ready_at") or ""
        if ((x.get("job") or {}).get("website") != "ready" or not x.get("email") or not ready or x.get("draft") or x.get("unread")
                or ready <= max(x.get("delivered") or "", x.get("held") or "")):
            continue
        try:
            maker.pictures(x)
            bad = look.broken(maker.folder(x))
            if not bad:
                deliver(x["id"])
                return
            why = f"I didn't send their website because it looks broken: {bad} Fix: crimson leads change {x['id']} \"words\", then deliver {x['id']}"
        except claude.ClaudeDown:
            _down["until"] = time.time() + 1800
            return
        except Exception as e:
            store.log("deliver_failed", id=x["id"], error=str(e)[:200])
            why = f"I couldn't send their website: {str(e)[:120]}. Try: crimson leads deliver {x['id']}"
        store.update(x["id"], held=store.now(), needs_him=why)
        notify(f"{x['name']}: {why}")
        return


def files_for(x):
    made = [store.SITES / x["id"] / "preview.png", store.SITES / x["id"] / "phone.png", ads.file(x["id"])]
    return [str(f) for f in made if f.exists()]


def _price():
    m = re.search(r"\$[\d,]+", store.settings()["price"])
    return m.group(0) if m else "we'll agree it first"


def deliver(lead_id):
    """Email the client the pictures of the site and/or the video."""
    x = store.get(lead_id)
    if x and (maker.folder(x) / "index.html").exists() and not (maker.folder(x) / "preview.png").exists():
        maker.pictures(x)
    files = files_for(x) if x else []
    if not files:
        raise RuntimeError("There's nothing built for that one yet.")
    if not x.get("email"):
        raise RuntimeError(f"There's no email for {x['name']}. Got one on the phone? crimson leads email {x['id']} THEIR@EMAIL. "
                           f"Or make a link you can text them: crimson leads preview {x['id']}")
    if sum(store.Path(f).stat().st_size for f in files) > 18_000_000:
        raise RuntimeError("The files are too big to email; send them another way (they're in data/leads).")
    site = any(f.endswith(".png") for f in files)
    what = " and ".join(w for w, ok in (("a look at your website (on a computer and on a phone)", site),
                                        ("your video ad", any(f.endswith(".mp4") for f in files))) if ok)
    again = bool(x.get("delivered"))
    gaps = maker.blanks(x) if site else []
    live = (x.get("live") or {}).get("url") if not (x.get("live") or {}).get("preview") else None
    body = (f"Hi,\n\nHere's {'the updated version with your changes' if again else what}, attached."
            + (f" It's also live at {live}" if live else "")
            + ("\n\nA few details are still blank (in [brackets]): " + ", ".join(g.strip("[]") for g in gaps[:6])
               + ". Send them over and I'll fill them in." if gaps else "")
            + "\n\nHave a look and tell me what you'd change, or if it's good to go."
            + (f" I'll walk you through it on {x['meeting']['said']}." if x.get("meeting") and not x["meeting"].get("over") else
               " I can also walk you through it on a short video call, if you tell me a day that suits.")
            + ("" if live else f" Looking is free. The price, if you decide to keep it: {_price()}. Nothing goes live until you're happy with it."))
    store.update(lead_id, delivered=store.now(), draft={"kind": "delivery", "subject": _re(x), "files": files, "body": body})
    return x


def set_email(lead_id, address):
    """An address the owner gave him on the phone."""
    address = address.strip().lower()
    if not re.fullmatch(r"[^@\s,;<>]+@[a-z0-9-]+(\.[a-z0-9-]+)+", address):
        raise RuntimeError("That doesn't look like an email address.")
    x = store.get(lead_id)
    if not x:
        raise RuntimeError("No business with that number.")
    if store.is_blocked({**x, "email": address}):
        raise RuntimeError(f"{x['name']} (or that address) is on the do-not-contact list.")
    return store.update(x["id"], email=address, note=f"Email from the phone call: {address}")


def called(lead_id, result, said=""):
    """After he phones someone: yes / no / later / stop, and what the owner said (the website uses it)."""
    x = store.get(lead_id)
    if not x:
        raise RuntimeError("No business with that number.")
    if result not in ("yes", "no", "later", "stop"):
        raise RuntimeError("Say yes, no, later or stop.")
    if said:
        with store.locked() as all_leads:
            for y in all_leads:
                if y["id"] == x["id"]:
                    y["history"].append({"at": store.now(), "who": "them", "kind": "phone", "text": f"(on the phone) {said[:3000]}"})
    if result == "yes":
        job = {"website": "todo", **(x.get("job") or {})}
        more = _change_request(x, said, by="phone") if said and job["website"] == "ready" else {}   # a draft was already built
        store.update(lead_id, status="won", **{"job": job, **more}, note="Said yes on the phone.")
    elif result == "later":
        job = {"website": "todo", **(x.get("job") or {})} if store.settings()["build_ahead"] else x.get("job")
        store.update(lead_id, listed="", job=job, note="Asked to be called another time. A draft site gets built to show them.")
    elif result in ("no", "stop"):
        if result == "stop":
            store.block(x, "asked to stop (phone)")
        store.update(lead_id, status="optout" if result == "stop" else "no", draft=None, note=f"Said {result} on the phone.")
    return x


# ---------------------------------------------------------------- the daily report
def list_more(area=None):
    """Put more businesses on today's list (no website first), only from one area if given. Returns the ones added."""
    s = store.settings()
    pool = sorted((x for x in store.leads("call") if x["phone"] and not x.get("listed") and not store.is_blocked(x)
                   and (x["website"] or x.get("looked")) and _fits(x) and area in (None, x["area"])),
                  key=lambda x: (bool(x["website"]) and not x["issues"], bool(x["website"])))[:s["call_list"]]
    try:
        lines = writer.call_openers(pool) if pool else {}
    except Exception as e:
        store.log("openers_failed", error=str(e)[:200])
        lines = {}
    for x in pool:
        job = {"website": "todo", **(x.get("job") or {})} if s["build_ahead"] else x.get("job")
        store.update(x["id"], listed=store.today(), opener=lines.get(x["id"], ""), job=job)
    return pool


def call_list():
    """Today's businesses to phone (the same list all day)."""
    todays = lambda: [x for x in store.leads("call") if x.get("listed") == store.today()]
    if not todays():
        list_more()
    return todays()


def report():
    """Everything since yesterday, as Markdown; also saved in data/leads/reports/."""
    everyone, new = store.leads(), lambda at: store.age_days(at) < 1
    touched = [x for x in everyone if any(new(h["at"]) and h["who"] != "us" for h in x["history"])]
    sent = [(x, h) for x in everyone for h in _ours(x, "first", "followup") if new(h["at"])]
    s = store.settings()
    out = [f"# Leads report, {time.strftime('%A %B %-d')}", "",
           f"Found {sum(new(x['found']) for x in everyone)} businesses, emailed {len(sent)}, "
           f"{len([x for x in touched if any(h['who'] == 'them' and h.get('kind') != 'phone' and new(h['at']) for h in x['history'])])} wrote back. "
           f"All time: {len(everyone)} found, {sum(bool(_ours(x, 'first')) for x in everyone)} emailed, "
           f"{sum(x['status'] == 'won' for x in everyone)} said yes."]
    if not s["sending"]:
        need = mail.missing()
        out += ["", f"**Sending is off.** {sum(bool(x.get('draft')) for x in everyone)} drafts are waiting. "
                + ("Still needed: " + ", ".join(need) if need else f"It starts by itself on {s['send_from']}." if s["send_from"] else
                   "Turn it on with `crimson leads on`.")]
    coming = sorted((x for x in everyone if x.get("meeting") and not x["meeting"].get("over") and x["status"] not in ("no", "optout")),
                    key=meet.start_of)
    if coming:
        out += ["", "## Video meetings (your time)"] + [f"- **{meet.mine(x)}** {x['name']} (#{x['id']}). Their site: `crimson leads open {x['id']}`"
                                                        for x in coming]
    built = [x for x in everyone if x["status"] != "won" and new(x.get("ready_at") or "2000-01-01T00:00:00")]
    if built:
        out += ["", "## Draft sites built"] + [f"- {x['name']}, {x['area']}: `crimson leads open {x['id']}`" for x in built]
    needs = [x for x in everyone if x.get("needs_him")]
    if needs:
        out += ["", "## Needs you"] + [f"- **{x['name']}** (#{x['id']}): {x['needs_him']} {store.show_phone(x['phone'])}" for x in needs]
    won = [x for x in store.leads("won")]
    if won:
        out += ["", "## Clients"] + [f"- **{x['name']}** (#{x['id']}): " + ", ".join(f"{k} {v}" for k, v in (x.get("job") or {}).items())
                                     + (", happy with it" if x.get("approved") else "")
                                     + _online(x) for x in won]
    if touched:
        out += ["", "## Conversations"]
        for x in touched:
            out += ["", f"### {x['name']}, {x['area']} (#{x['id']}): {x['status']}"]
            for h in x["history"]:
                who = {"us": "Bot", "them": "Owner", "note": "Note"}[h["who"]]
                out.append(f"- **{who}** {h['at'][5:16].replace('T', ' ')}: " + " ".join(h["text"].split())[:900])
    if sent:
        out += ["", "## Emailed"] + [f"- {x['name']}, {x['area']}: \"{h['subject']}\"" for x, h in sent]
    calls = call_list()
    if calls:
        out += ["", "## Call these"]
        for x in calls:
            out.append(f"- **{store.show_phone(x['phone'])}** {x['name']}, {x['kind']}, {x['area']} (#{x['id']}). "
                       + "; ".join(x["issues"]) + (f". Preview: `crimson leads open {x['id']}`" if built(x) else "")
                       + (f". Say: \"{x['opener']}\"" if x.get("opener") else ""))
            out += [f"  - {u}" for u in x["social"][:3]]
    text = "\n".join(out) + "\n"
    (store.REPORTS / f"{store.today()}.md").write_text(text, encoding="utf-8")
    return text


def _online(x):
    live = x.get("live")
    return f", {'preview' if live.get('preview') else 'live'} at {live['url']}" if live else ""


def status():
    s, everyone = store.settings(), store.leads()
    n = lambda *st: sum(x["status"] in st for x in everyone)
    need = mail.missing()
    parts = [f"Leads bot is {'on' if s['enabled'] else 'paused'}, sending is {'on' if s['sending'] else 'off'}.",
             f"{len(everyone)} businesses found, {sum(bool(_ours(x, 'first')) for x in everyone)} emailed, {n('replied')} talking, "
             f"{n('won')} said yes, {n('no', 'optout')} said no, {sum(bool(x.get('bounced')) for x in everyone)} bounced.",
             f"{sum((store.SITES / x['id'] / 'index.html').exists() for x in everyone)} websites built. "
             f"{sum(bool(x.get('draft')) for x in everyone)} drafts waiting, {n('call')} to phone. Limit today: {cap()} new emails."]
    if need:
        parts.append("Before it can email: " + ", ".join(need) + ".")
    elif s["send_from"] and not s["sending"]:
        parts.append(f"Emailing starts by itself on {s['send_from']}.")
    parts += [f"Video meeting: {x['name']}, {meet.mine(x)}." for x in everyone if x.get("meeting") and not x["meeting"].get("over")
              and x["status"] not in ("no", "optout")][:5]
    parts += [f"Needs him: {x['name']}, {x['needs_him']}" for x in everyone if x.get("needs_him")][:5]
    parts += [f"Client: {x['name']}, " + ", ".join(f"{k} {v}" for k, v in (x.get("job") or {}).items())
              + _online(x) for x in store.leads("won")][:8]
    return " ".join(parts)


# ---------------------------------------------------------------- the clock
def tick():
    s = store.settings()
    if not s["enabled"]:
        return "paused"
    with store.only_one("tick") as mine:
        if not mine:
            return "already running"
        if s["send_from"] and s["send_from"] <= store.today() and not mail.missing():   # the mailbox has warmed up
            store.set_setting(sending=True, send_from="")
            notify("Your mailbox is warmed up, so I've started emailing businesses.")
        meetings_soon()
        if not mail.missing():
            try:
                mail.read_replies()
            except Exception as e:
                store.log("mailbox_failed", error=str(e)[:300])
                return "mailbox problem"   # never send while opt-outs can't be read
            answer_replies()
        deliver_ready()
        send_next()
        build_some()
        h = datetime.now().hour
        if h >= 6 and s.get("found_on") != store.today():
            store.set_setting(found_on=store.today())
            finder.find()
            write_drafts()
        if h >= s["report_hour"] and not (store.REPORTS / f"{store.today()}.md").exists():
            report()
            notify("Today's leads report is ready, with your call list.")
        return "ok"


def run_forever(every=300):
    time.sleep(180)
    while True:
        try:
            tick()
        except Exception as e:
            store.log("tick_failed", error=str(e)[:300])
        time.sleep(every)


def find_in_background():
    def go():
        try:
            area, n = finder.find()
            write_drafts()
            notify(f"Found {n} new businesses in {area}.")
        except Exception as e:
            store.log("find_failed", error=str(e)[:300])
    threading.Thread(target=go, daemon=True).start()
