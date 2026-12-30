"""Video meetings where he shows an owner their website on a shared screen.

The bot offers open times in the owner's own time zone, and code (never Claude) checks the time is really free, writes the
confirmation with the link, attaches a calendar invite and puts it on the Mac's calendar.
His one permanent room is LEADS_MEETING_LINK in .env (Google Meet: New meeting > Create a meeting for later).
Hours he takes meetings, in this Mac's time: crimson leads set meeting_hours 14-20 (weekdays), set weekend_hours 10-17.
It doesn't see other things on his calendar, only meetings it booked itself."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from crimson import config, mac_calendar

from . import store

MINUTES = 30
NOTICE_HOURS = 18
DAYS_AHEAD = 10
CLOSED = {"01-01", "07-04", "12-24", "12-25", "12-31"}

E, C, M, P = "America/New_York", "America/Chicago", "America/Denver", "America/Los_Angeles"
STATES = {**dict.fromkeys("CT DE DC FL GA IN KY ME MD MA MI NH NJ NY NC OH PA RI SC VT VA WV".split(), E),
          **dict.fromkeys("AL AR IL IA KS LA MN MS MO NE ND OK SD TN TX WI".split(), C),
          **dict.fromkeys("CO ID MT NM UT WY".split(), M), **dict.fromkeys("CA NV OR WA".split(), P),
          "AZ": "America/Phoenix", "AK": "America/Anchorage", "HI": "Pacific/Honolulu"}
CITIES = {"Knoxville, TN": E, "Chattanooga, TN": E, "El Paso, TX": M, "Pensacola, FL": C, "Coeur d'Alene, ID": P}   # not like the rest of their state
NAMES = {E: "Eastern", C: "Central", M: "Mountain", P: "Pacific", "America/Phoenix": "Arizona", "America/Anchorage": "Alaska",
         "Pacific/Honolulu": "Hawaii"}


def zone(x):
    return CITIES.get(x["area"]) or STATES.get(x["area"].rsplit(",", 1)[-1].strip().upper(), P)


def link():
    return config.get("LEADS_MEETING_LINK")


def start_of(x):
    """A lead's booked meeting as a time with a zone, or None."""
    return datetime.fromisoformat(x["meeting"]["at"]) if x.get("meeting") else None


def open_times(x, now=None):
    """Free starts, as times in the owner's zone."""
    now = now or datetime.now().astimezone()
    s = store.settings()
    taken = [start_of(y) for y in store.leads() if y.get("meeting") and y["id"] != x["id"]]
    out, tz = [], ZoneInfo(zone(x))
    for d in range(DAYS_AHEAD + 1):
        day = now.replace(tzinfo=None, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=d)
        if day.strftime("%m-%d") in CLOSED:
            continue
        first, last = s["weekend_hours" if day.weekday() > 4 else "meeting_hours"]
        for half in range(first * 2, last * 2):
            t = (day + timedelta(minutes=30 * half)).astimezone()   # a plain time is this Mac's time
            theirs = t.astimezone(tz)
            if t < now + timedelta(hours=NOTICE_HOURS) or not 8 <= theirs.hour < 20:   # never late in the evening for them
                continue
            if all(abs(t - other) >= timedelta(minutes=MINUTES) for other in taken):
                out.append(theirs)
    return out


def for_claude(x):
    """The open times as a short list, a line a day."""
    days = {}
    for t in open_times(x):
        days.setdefault(t.strftime("%A %Y-%m-%d"), []).append(t.strftime("%H:%M"))
    return "\n".join(f"{d}: {', '.join(ts)}" for d, ts in days.items()) or "(none in the next days)"


def pick(x, text):
    """'2027-01-05 14:00' in the owner's zone -> that open time, or None if it isn't free."""
    try:
        want = datetime.strptime(str(text or "").strip()[:16].replace("T", " "), "%Y-%m-%d %H:%M")
    except ValueError:
        return None
    return next((t for t in open_times(x) if t.replace(tzinfo=None) == want), None)


def say(t, tz):
    t = t.astimezone(ZoneInfo(tz))
    return f"{t.strftime('%A, %B')} {t.day} at {t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'} ({NAMES[tz]} time)"


def _ics(x, t):
    folder = store.DATA / "meetings"
    folder.mkdir(exist_ok=True)
    utc = lambda d: d.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    safe = lambda s: str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Crimson//Leads//EN", "METHOD:PUBLISH", "BEGIN:VEVENT",
             f"UID:lead-{x['id']}@{store.domain(config.get('LEADS_EMAIL')) or 'crimson.local'}",
             f"SEQUENCE:{int(datetime.now().timestamp())}", f"DTSTAMP:{utc(datetime.now().astimezone())}",
             f"DTSTART:{utc(t)}", f"DTEND:{utc(t + timedelta(minutes=MINUTES))}",
             f"SUMMARY:{safe('Your website, with ' + (config.get('LEADS_FROM_NAME') or 'us'))}",
             f"LOCATION:{safe(link())}", f"DESCRIPTION:{safe('Join: ' + link())}", "END:VEVENT", "END:VCALENDAR"]
    f = folder / f"meeting-{x['id']}.ics"
    f.write_text("\r\n".join(lines) + "\r\n", encoding="utf-8")
    return str(f)


def book(x, t):
    """Returns (what to save on the lead, the confirmation text, files). Also puts it on the Mac's calendar."""
    said = say(t, zone(x))
    text = (f"You're booked for {said}. It takes about 20 minutes, and I'll share my screen to show you the website.\n\n"
            + (f"Join here: {link()}\n\n" if link() else "I'll send you the link before then.\n\n")
            + "The invite is attached. If the time stops working, just reply with a better one.")
    try:
        mac_calendar.create_event(f"Show {x['name']} their website", mac_calendar.When(t.astimezone().replace(tzinfo=None), MINUTES),
                                  config.get("CRIMSON_CALENDAR"),
                                  f"{link()}\n{store.show_phone(x['phone'])}\nSee it first: crimson leads open {x['id']}")
        on_calendar = True
    except Exception as e:
        store.log("calendar_failed", id=x["id"], error=str(e)[:200])
        on_calendar = False
    return {"at": t.isoformat(), "said": said, "on_calendar": on_calendar}, text, [_ics(x, t)]


def mine(x):
    """His own time for a lead's meeting, for notifications and the report."""
    t = start_of(x).astimezone()
    return f"{t.strftime('%a %b')} {t.day}, {t.hour % 12 or 12}:{t.minute:02d} {'AM' if t.hour < 12 else 'PM'}"
