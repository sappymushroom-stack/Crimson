"""The outreach page (http://localhost:7777/outreach, or `crimson leads page`): the businesses he contacts himself, each with
its preview, a call button, what to say, a message to copy, its social pages, and buttons to log the answer.
command/server.py serves it. Nothing here calls, texts or messages anyone: he does, one at a time."""
import re
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import quote_plus
from zoneinfo import ZoneInfo

from crimson import config

from . import bot, claude, finder, maker, meet, publish, store

HTML = Path(__file__).with_name("page.html")
_job = {"text": "", "busy": False}   # the search or list-making running right now
_links = threading.Lock()


def me():
    return config.get("LEADS_FROM_NAME") or store.settings()["your_name"]


def _message(x, ready):
    """A short message he can paste into Facebook or Instagram. Says a preview exists only if it does."""
    why = "I couldn't find a website for" if not x["website"] else "I took a look at the website for"
    made = "so I made you a free preview of one" if ready and not x["website"] else \
        "and I made you a free preview of a new one" if ready else "and I'd like to make you a free preview of a new one"
    return (f"Hi, I'm {me()}. I build websites for small businesses. {why} {x['name']}, {made}. No obligation: it's {bot._price()} "
            f"only if you want to keep it. {'Want me to send you the link?' if ready else 'Want to see one?'}")


def _card(x):
    ready, live, now = bot.built(x), x.get("live") or {}, datetime.now(ZoneInfo(meet.zone(x)))
    opener = x.get("opener") or ""
    said = [h["text"] for h in x["history"] if h["who"] == "them"]
    return {"id": x["id"], "name": x["name"], "kind": x["kind"].replace("_", " "), "area": x["area"], "status": x["status"],
            "phone": store.show_phone(x["phone"]), "tel": x["phone"], "why": x["issues"], "website": _web(x["website"]),
            "social": [u for u in map(_web, x["social"]) if u][:4], "listed": x.get("listed") or "",
            "maps": "https://www.google.com/maps/search/?api=1&query=" + quote_plus(f"{x['name']} {x['area']}"),
            "time": f"{now.hour % 12 or 12}:{now.minute:02d} {'AM' if now.hour < 12 else 'PM'}", "open": 9 <= now.hour < 18,
            "ready": ready, "job": (x.get("job") or {}).get("website") or "", "blanks": len(maker.blanks(x)) if ready else 0,
            "say": opener.replace("[your name]", me()) if "preview" in opener else _message(x, ready),   # older lines didn't offer one
             "message": _message(x, ready),
            "link": live.get("url") or "", "live": bool(live) and not live.get("preview"),
            "text": f"Hi, it's {me()}. Here's the free preview I made for {x['name']}: {live['url']}  Tell me what you'd change. "
                    f"It's {bot._price()} if you'd like to keep it." if live.get("url") else "",
            "said": said[-1] if said else "", "needs": x.get("needs_him") or ""}


def _web(u):
    return u if re.match(r"https?://", str(u or ""), re.I) else ""


def data():
    everyone = store.leads()
    todo = sorted((x for x in everyone if x["status"] == "call" and x.get("listed") and x["phone"] and not store.is_blocked(x)),
                  key=lambda x: (x["listed"], -int(x["id"])), reverse=True)
    return {"todo": [_card(x) for x in todo], "clients": [_card(x) for x in everyone if x["status"] in ("won", "replied")],
            "job": _job, "price": bot._price(), "waiting": sum(x["status"] == "call" and not x.get("listed") for x in everyone)}


def _background(text, work):
    if _job["busy"]:
        raise RuntimeError("Still busy with the last one. Give it a few minutes.")
    _job.update(busy=True, text=text)

    def go():
        try:
            _job["text"] = work()
        except claude.ClaudeDown:
            _job["text"] = "Claude can't answer right now. Try again later."
        except Exception as e:
            store.log("page_job_failed", error=str(e)[:200])
            _job["text"] = f"That didn't work: {str(e)[:150]}"
        finally:
            _job["busy"] = False
    threading.Thread(target=go, daemon=True).start()


def _find(area):
    finder.find(area)
    n = len(bot.list_more(area))
    return f"Added {n} businesses in {area}. Their previews get built over the next hour or so." if n else f"No new businesses to phone in {area}."


def act(req):
    """One button press. Returns a short message; raises RuntimeError with plain words when it can't."""
    do, x = req.get("do"), store.get(str(req.get("id", "")))
    if do == "find":
        m = re.fullmatch(r"\s*([A-Za-z .'-]{2,40}),\s*([A-Za-z]{2})\s*", str(req.get("area", "")))
        if not m or m.group(2).upper() not in meet.STATES:
            raise RuntimeError("Write it like this: Boise, ID")
        area = f"{' '.join(m.group(1).split()).title()}, {m.group(2).upper()}"
        _background(f"Looking for businesses in {area}. This takes about 5 minutes.", lambda: _find(area))
        return _job["text"]
    if do == "more":
        _background("Picking more businesses...", lambda: f"Added {len(bot.list_more())} more.")
        return _job["text"]
    if not x:
        raise RuntimeError("That business isn't on the list any more.")
    if do == "log":
        bot.called(x["id"], req.get("result"), str(req.get("said") or "").strip())
        return {"yes": f"{x['name']} said yes. Their preview gets updated with what they told you.",
                "later": f"{x['name']} goes back in line for another day.", "no": f"{x['name']} isn't interested.",
                "stop": f"{x['name']} will never be contacted again."}[req["result"]]
    if do == "email":
        bot.set_email(x["id"], str(req.get("email", "")))
        return "Email saved."
    if do == "build":
        if (x.get("job") or {}).get("website") not in ("todo", "change"):
            store.update(x["id"], job={**(x.get("job") or {}), "website": "todo"}, website_tries=0)
        return "It's in line. A few get built every 5 minutes."
    if do == "link":
        if not bot.built(x):
            raise RuntimeError("Their preview isn't built yet.")
        with _links:   # two clicks must not publish twice
            return "Link ready: " + publish.publish(x["id"], preview=True)
    raise RuntimeError("Unknown button.")


def site_file(path):
    """/outreach/site/<id>/index.html or photos/<name> -> (bytes, type), or None."""
    m = re.fullmatch(r"/outreach/site/(\d+)/(index\.html|photos/[\w-]+\.(?:jpg|jpeg|png|webp))", path)
    f = store.SITES / m.group(1) / m.group(2) if m else None
    if not f or not f.is_file():
        return None
    return f.read_bytes(), {"html": "text/html; charset=utf-8", "png": "image/png", "webp": "image/webp"}.get(f.suffix[1:], "image/jpeg")
