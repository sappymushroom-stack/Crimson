"""Daily brief: the short rundown Crimson gives when the page opens.

  Before 5 PM local time  -> what's on today
  At or after 5 PM        -> a preview of tomorrow

Each period (today / tomorrow-preview) is given at most once per day; the last one given is kept in
data/brief.json ({"date": "2026-12-18", "period": "today"}). Delete that file to hear the brief again.

Events only come from a calendar feature if one exists: a module crimson/skills/calendar.py with
    events_on(day: datetime.date) -> list of {"title": str, "start": "HH:MM" or "" for all-day}
Until that exists, the brief honestly says no events are on file. Nothing is invented and nothing
leaves the Mac: the wording is built right here, no Claude call.
"""
import datetime
import importlib
import importlib.util
import json
import threading

from . import config

STATE_FILE = config.DATA_DIR / "brief.json"
EVENING_HOUR = 17          # 5:00 PM: from here on, preview tomorrow instead of today
MAX_SPOKEN = 4             # read out at most this many events, then "plus N more"
_lock = threading.Lock()


def _read_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_state(data):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


def events_for(day):
    """The stored events for that day, or None when there's no calendar feature (or it failed)."""
    if importlib.util.find_spec("crimson.skills.calendar") is None:
        return None
    try:
        cal = importlib.import_module("crimson.skills.calendar")
        return list(cal.events_on(day) or [])
    except Exception:
        return None


def _clock(hhmm):
    """'14:30' -> '2:30 PM', '09:00' -> '9 AM'. Anything unreadable -> ''."""
    try:
        t = datetime.datetime.strptime(str(hhmm).strip(), "%H:%M")
    except ValueError:
        return ""
    return t.strftime("%-I %p") if t.minute == 0 else t.strftime("%-I:%M %p")


def _say_list(items):
    if len(items) == 1:
        return items[0]
    return ", ".join(items[:-1]) + " and " + items[-1]


def compose(period, events):
    """The spoken brief. period is 'today' or 'tomorrow'; events is a list, or None (no calendar)."""
    when = "today" if period == "today" else "tomorrow"
    if not events:
        return f"No events on file for {when}."
    events = sorted(events, key=lambda e: str(e.get("start") or ""))  # all-day ('') first, then by time
    spoken = []
    for e in events[:MAX_SPOKEN]:
        title = str(e.get("title") or "").strip() or "something untitled"
        at = _clock(e.get("start") or "")
        spoken.append(f"{title} at {at}" if at else title)
    extra = len(events) - MAX_SPOKEN
    if extra > 0:
        spoken.append(f"{extra} more")
    lead = "On the books today" if period == "today" else "Tomorrow you've got"
    return f"{lead}: {_say_list(spoken)}."


def take(now=None):
    """The brief if this period's hasn't been given yet (and mark it given), else ''."""
    now = now or datetime.datetime.now()     # the Mac's local time
    period = "today" if now.hour < EVENING_HOUR else "tomorrow"
    day = now.date() if period == "today" else now.date() + datetime.timedelta(days=1)
    with _lock:
        state = _read_state()
        if state.get("date") == now.date().isoformat() and state.get("period") == period:
            return ""
        _write_state({"date": now.date().isoformat(), "period": period})
    return compose(period, events_for(day))
