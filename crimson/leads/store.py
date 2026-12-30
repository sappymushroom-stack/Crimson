"""Where the leads bot keeps its state: data/leads/ (gitignored).

  leads.json     every business, its status and the whole conversation
  settings.json  on/off, emails a day, areas, kinds of business, what he sells
  blocked.json   do-not-contact: emails, website domains and phones that opted out or bounced. Never emptied.
  seen.json      mailbox messages already handled
  sites/         the websites built for clients (ads: data/ads/, see crimson/ads/)
  reports/       one Markdown report a day

A lead's status:  new -> sent -> replied -> won        (or no / optout / bounced / failed)
                  call = no email address, he phones them;  called = he did
"""
import fcntl
import json
import os
import re
import time
from contextlib import contextmanager
from pathlib import Path  # noqa: F401  (bot.py uses store.Path)

from crimson import config

DATA = config.DATA_DIR / "leads"
LEADS, SETTINGS, BLOCKED, SEEN = (DATA / f"{n}.json" for n in ("leads", "settings", "blocked", "seen"))
SITES, REPORTS = DATA / "sites", DATA / "reports"
LOG = config.LOG_DIR / "leads.log"

DEFAULTS = {
    "enabled": True,       # find businesses and write drafts every day
    "sending": False,      # actually email people (crimson leads on)
    "auto_reply": True,    # answer owners who write back; off: he answers them himself
    "per_day": 25,         # most new emails a day. It starts at 10 and grows by 5 a week, so the mailbox isn't flagged.
    "hours": [9, 16],      # first emails and follow-ups go out on weekdays between these hours (Mac's time)
    "followup_days": 4,    # one polite follow-up if there's no answer
    "call_list": 15,       # businesses to phone, per day
    "report_hour": 17,
    "your_name": "Brodie",  # how he introduces himself on the phone
    "build_ahead": True,   # build a free preview site before the first email, and for the day's call list
    "auto_deliver": True,  # after a yes, email them pictures of the site without waiting for him
    "meeting_hours": [14, 20],   # weekdays, when he can show an owner their site on video (Mac's time; his hours)
    "weekend_hours": [10, 17],   # the same for Saturday and Sunday; [0, 0] for none
    "send_from": "",       # sending turns itself on this day (setup sets it, so a new mailbox can warm up)
    "offer": "a custom website",
    "price": "the website is $500 if they want to keep it. Seeing the preview is free, with no obligation",   # ads: crimson/ads/
    # It works through these one a day. Change with: crimson leads areas "Boise, ID" "Austin, TX"
    "areas": ["Boise, ID", "Tulsa, OK", "Knoxville, TN", "Spokane, WA", "Wichita, KS", "Mobile, AL", "Reno, NV",
              "Des Moines, IA", "Tucson, AZ", "Greensboro, NC", "Fresno, CA", "Toledo, OH", "El Paso, TX",
              "Omaha, NE", "Lakeland, FL", "Fort Wayne, IN", "Shreveport, LA", "Grand Rapids, MI", "Macon, GA",
              "Albuquerque, NM", "Springfield, MO", "Rochester, NY", "Salem, OR", "Columbia, SC", "Lubbock, TX"],
    "kinds": ["plumber", "electrician", "hvac", "roofer", "painter", "carpenter", "gardener", "car_repair",
              "hairdresser", "beauty", "cleaning", "restaurant", "cafe", "bakery", "florist", "pet_grooming"],
}

for d in (SITES, REPORTS, config.LOG_DIR):
    d.mkdir(parents=True, exist_ok=True)
os.chmod(DATA, 0o700)


def log(event, **info):
    line = json.dumps({"at": now(), "event": event, **info}, default=str)
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    print(f"[leads] {event} {info}", flush=True)


def now():
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def today():
    return time.strftime("%Y-%m-%d")


def age_days(stamp):
    return (time.time() - time.mktime(time.strptime(stamp[:19], "%Y-%m-%dT%H:%M:%S"))) / 86400


def read(path, default):
    """A missing file is the default. A damaged one is an error: starting over would forget who opted out."""
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return default


def write(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


@contextmanager
def locked(path=LEADS, default=None):
    """A JSON file, locked so the server and the command line never write it at the same time. Don't nest."""
    with open(DATA / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        obj = read(path, [] if default is None else default)
        yield obj
        write(path, obj)


@contextmanager
def only_one(name):
    """True if nobody else (server or terminal) is doing this job right now, else False."""
    with open(DATA / f".{name}", "w") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            yield False
            return
        yield True


def settings():
    return {**DEFAULTS, **read(SETTINGS, {})}


def set_setting(**changes):
    with locked(SETTINGS, {}) as s:
        s.update(changes)
    log("settings", **changes)


# ---------------------------------------------------------------- leads
def leads(*status):
    return [x for x in read(LEADS, []) if not status or x["status"] in status]


def get(lead_id):
    return next((x for x in leads() if x["id"] == str(lead_id)), None)


def update(lead_id, note=None, **changes):
    """Change a lead; note adds a line to its history."""
    with locked() as all_leads:
        for x in all_leads:
            if x["id"] == lead_id:
                x.update(changes)
                if note:
                    x["history"].append({"at": now(), "who": "note", "text": note})
                return x
    return None


def domain(url_or_email):
    d = re.sub(r"^https?://", "", str(url_or_email or "").lower()).split("@")[-1].split("/")[0].split(":")[0]
    return d.removeprefix("www.")


def phone(raw):
    """A US number as 10 digits, or ''."""
    d = re.sub(r"\D", "", re.split(r"[;,/]|ext|x", str(raw or ""))[0])
    d = d[1:] if len(d) == 11 and d[0] == "1" else d
    return d if len(d) == 10 and d[0] not in "01" else ""


def show_phone(p):
    return f"({p[:3]}) {p[3:6]}-{p[6:]}" if p else ""


SHARED = {"gmail.com", "yahoo.com", "hotmail.com", "outlook.com", "aol.com", "icloud.com", "live.com", "msn.com",
          "comcast.net", "att.net", "facebook.com", "instagram.com", "linkedin.com", "tiktok.com", "yelp.com",
          "business.site", "wixsite.com", "square.site", "weebly.com", "godaddysites.com", "linktr.ee"}


def _keys(x):
    """What identifies a business: its email, phone and own web domain."""
    keys = {str(x.get("email") or "").lower(), str(x.get("reply_to") or "").lower(), x.get("phone")}
    for d in (domain(x.get("website")), domain(x.get("email"))):
        if d not in SHARED:
            keys.add(d)
    return {k for k in keys if k}


def is_blocked(x):
    return bool(_keys(x) & set(read(BLOCKED, {})))


def block(x, why):
    with locked(BLOCKED, {}) as b:
        for k in _keys(x):
            b.setdefault(k, {"at": now(), "why": why})


def bounced(lead_id, why):
    """The address is dead: never use it again, but he can still phone them."""
    x = get(lead_id)
    with locked(BLOCKED, {}) as b:
        b.setdefault(x["email"].lower(), {"at": now(), "why": "bounced"})
    update(lead_id, note=why, email="", reply_to="", draft=None, sending=None, bounced=now(),
           status="call" if x["phone"] else "bounced")
    log("bounced", id=lead_id)


def add(found):
    """Save new businesses, skipping ones we already have or must not contact. Returns how many were new."""
    blocked, n = set(read(BLOCKED, {})), 0
    with locked() as all_leads:
        known = set().union(*(_keys(x) for x in all_leads)) if all_leads else set()
        names = {(x["name"].lower(), x["area"]) for x in all_leads}
        last = max((int(x["id"]) for x in all_leads), default=0)
        for x in found:
            keys = _keys(x)
            if not (x.get("email") or x.get("phone")) or keys & (known | blocked) or (x["name"].lower(), x["area"]) in names:
                continue
            last, n = last + 1, n + 1
            all_leads.append({"email": "", "phone": "", "website": "", "social": [], "issues": [], **x, "id": str(last),
                              "found": now(), "status": "new" if x.get("email") else "call", "history": []})
            known |= keys
            names.add((x["name"].lower(), x["area"]))
    return n
