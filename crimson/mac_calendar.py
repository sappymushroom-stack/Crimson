"""Adding events to the Mac's Calendar app ("Crimson, add dentist Thursday at 3 PM").

Claude pulls the pieces out of what Brodie said (title, date, time, duration) and passes them as words.
This module turns those words into a real date in code (so "Thursday" never depends on the model knowing
today's date), builds the spoken read-back, and creates the event with AppleScript through osascript.
Nothing leaves the Mac: Calendar itself decides which accounts the event syncs to.

    when = parse_when("Thursday", "3 PM", "90 minutes")   # -> When(start, minutes, all_day)
    say(spoken(when))                                      # "Thursday, December 24 at 3 PM, for an hour and a half"
    create_event("Dentist", when)                          # -> the calendar it went into

Which calendar: CRIMSON_CALENDAR in .env (a calendar's exact name), otherwise the first one you can write to.
"""
import re
import subprocess
from dataclasses import dataclass
from datetime import date, datetime, timedelta

DEFAULT_MINUTES = 60
MAX_MINUTES = 24 * 60

WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august",
          "september", "october", "november", "december"]
NUMBER_WORDS = {"a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
                "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "fifteen": 15, "twenty": 20,
                "thirty": 30, "forty": 40, "forty five": 45, "forty-five": 45, "ninety": 90}


@dataclass
class When:
    start: datetime
    minutes: int
    all_day: bool = False


def _clean(text):
    return " ".join(re.sub(r"[,]+", " ", str(text or "").lower()).split())


def _month(word):
    word = word.lower().rstrip(".")
    for i, m in enumerate(MONTHS):
        if len(word) >= 3 and m.startswith(word):
            return i + 1
    return None


def parse_date(text, today=None):
    """'Thursday', 'tomorrow', 'next friday', 'december 20th', '20 dec', '12/20', '2026-12-20', 'in 3 days'.
    Returns a date, or raises ValueError with something Crimson can say."""
    today = today or date.today()
    t = _clean(text)
    t = re.sub(r"^(?:on|this coming|this|the)\s+", "", t)
    if t in ("", "today", "tonight", "this evening", "this afternoon", "this morning"):
        return today
    if t in ("tomorrow", "tomorrow night", "tomorrow morning", "tomorrow afternoon", "tomorrow evening"):
        return today + timedelta(days=1)
    if t in ("day after tomorrow", "the day after tomorrow"):
        return today + timedelta(days=2)
    m = re.fullmatch(r"in (\w+(?: \w+)?) (day|days|week|weeks)", t)
    if m:
        n = int(m.group(1)) if m.group(1).isdigit() else NUMBER_WORDS.get(m.group(1))
        if n:
            return today + timedelta(days=n * (7 if m.group(2).startswith("week") else 1))
    m = re.fullmatch(r"(next |coming )?(mon|tue|tues|wed|thu|thur|thurs|fri|sat|sun)[a-z]*", t)
    if m:
        target = next(i for i, d in enumerate(WEEKDAYS) if d.startswith(m.group(2)[:3]))
        ahead = (target - today.weekday()) % 7
        if ahead == 0 and m.group(1):
            ahead = 7   # "next Thursday" said on a Thursday means a week from today
        return today + timedelta(days=ahead)   # plain "Thursday" on a Thursday: today (the read-back says so)
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})", t)
    if m:
        return _real_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.fullmatch(r"(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?", t)   # US order: month/day
    if m:
        year = int(m.group(3)) if m.group(3) else None
        return _with_year(int(m.group(1)), int(m.group(2)), year if not year or year > 99 else 2000 + year, today)
    m = re.fullmatch(r"([a-z]+)\.? (\d{1,2})(?:st|nd|rd|th)?(?: (\d{4}))?", t)    # december 20th (2027)
    if m and _month(m.group(1)):
        return _with_year(_month(m.group(1)), int(m.group(2)), int(m.group(3)) if m.group(3) else None, today)
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?(?: of)? ([a-z]+)\.?(?: (\d{4}))?", t)   # 20th of december
    if m and _month(m.group(2)):
        return _with_year(_month(m.group(2)), int(m.group(1)), int(m.group(3)) if m.group(3) else None, today)
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)", t)   # "the 20th": this month, or next month if it's gone
    if m:
        d = int(m.group(1))
        try:
            when = _real_date(today.year, today.month, d)
        except ValueError:
            when = None
        if when and when >= today:
            return when
        y, mo = (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)
        return _real_date(y, mo, d)
    raise ValueError(f"I didn't catch the date \"{text}\". Which day should it be?")


def _real_date(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        raise ValueError("That date doesn't exist. Which day did you mean?") from None


def _with_year(month, day, year, today):
    """A month and day without a year means the next time that date comes around."""
    if year:
        return _real_date(year, month, day)
    when = _real_date(today.year, month, day)
    return when if when >= today else _real_date(today.year + 1, month, day)


def parse_time(text):
    """'3 PM', '3pm', '3:30 p.m.', '15:00', 'noon', 'midnight', '3' -> (hour, minute).
    A bare hour with no AM/PM is guessed the usual way: 7 to 11 is the morning, 12 to 6 the afternoon."""
    t = _clean(text).replace(".", "")
    t = re.sub(r"^(?:at|around|about)\s+", "", t)
    t = re.sub(r"\s*o ?clock\b", "", t)
    if t in ("noon", "midday", "12 noon"):
        return 12, 0
    if t in ("midnight", "12 midnight"):
        return 0, 0
    m = re.fullmatch(r"(\d{1,2})(?::?(\d{2}))?\s*(am|pm|a|p|in the morning|in the afternoon|in the evening|at night|tonight)?", t)
    if not m:
        raise ValueError(f"I didn't catch the time \"{text}\". What time should it be?")
    hour, minute, part = int(m.group(1)), int(m.group(2) or 0), m.group(3) or ""
    if minute > 59 or hour > 23:
        raise ValueError(f"\"{text}\" isn't a real time. What time should it be?")
    pm = part.startswith("p") or part in ("in the afternoon", "in the evening", "at night", "tonight")
    am = part.startswith("a") or part == "in the morning"
    if (pm or am) and hour > 12:
        raise ValueError(f"\"{text}\" isn't a real time. What time should it be?")
    if pm and hour < 12:
        hour += 12
    elif am and hour == 12:
        hour = 0
    elif not (pm or am) and 1 <= hour <= 6 and not m.group(1).startswith("0"):
        hour += 12   # "06:30" written 24-hour style stays in the morning
    return hour, minute


def parse_duration(text):
    """'1 hour', 'an hour and a half', '90 minutes', '30 min', '2h', '1.5 hours', 'half an hour', 45 -> minutes."""
    if isinstance(text, (int, float)) and not isinstance(text, bool):
        minutes = int(text)
    else:
        t = _clean(text)
        if not t:
            return DEFAULT_MINUTES
        t = re.sub(r"^(?:for|about|around)\s+", "", t)
        if t.isdigit():
            minutes = int(t)
        elif t in ("half an hour", "a half hour", "half hour"):
            minutes = 30
        elif t in ("an hour and a half", "one and a half hours", "1 and a half hours", "hour and a half"):
            minutes = 90
        elif t in ("quarter of an hour", "a quarter hour", "quarter hour"):
            minutes = 15
        else:
            minutes = 0
            for num, unit in re.findall(r"(\d+(?:\.\d+)?|[a-z]+(?:[ -]five)?)\s*(hours?|hrs?|h|minutes?|mins?|m)\b", t):
                n = float(num) if num[0].isdigit() else NUMBER_WORDS.get(num)
                if n is None:
                    continue
                minutes += n * 60 if unit.startswith("h") else n
            if "and a half" in t and minutes and minutes % 60 == 0:
                minutes += 30
            minutes = int(round(minutes))
            if not minutes:
                raise ValueError(f"I didn't catch how long \"{text}\" is. How long should it be?")
    if not 1 <= minutes <= MAX_MINUTES:
        raise ValueError("Events can be from 1 minute to 24 hours long. How long should it be?")
    return minutes


def parse_when(date_text, time_text, duration_text="", now=None):
    """The pieces Claude pulled out -> When. time_text 'all day' (or the date alone with all_day) makes an all-day event."""
    now = now or datetime.now()
    day = parse_date(date_text, now.date())
    if _clean(time_text) in ("all day", "all-day", "the whole day", "whole day"):
        return When(datetime(day.year, day.month, day.day), MAX_MINUTES, all_day=True)
    if not _clean(time_text):
        raise ValueError("What time should I put it at?")
    hour, minute = parse_time(time_text)
    start = datetime(day.year, day.month, day.day, hour, minute)
    if start < now - timedelta(minutes=5):
        if day == now.date() and re.search(r"\b(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*$", _clean(date_text)):
            start += timedelta(days=7)   # "Thursday at 9" said on Thursday afternoon: next week's Thursday
        else:
            raise ValueError(f"{_clock(start)} {'today' if day == now.date() else 'then'} has already passed. When should it be?")
    return When(start, parse_duration(duration_text))


def _clock(dt):
    h = dt.hour % 12 or 12
    if dt.hour == 12 and dt.minute == 0:
        return "noon"
    if dt.hour == 0 and dt.minute == 0:
        return "midnight"
    return f"{h}{':%02d' % dt.minute if dt.minute else ''} {'AM' if dt.hour < 12 else 'PM'}"


def _length(minutes):
    if minutes == 30:
        return "half an hour"
    if minutes == 60:
        return "an hour"
    if minutes == 90:
        return "an hour and a half"
    h, m = divmod(minutes, 60)
    parts = ([f"{h} hour{'s' if h > 1 else ''}"] if h else []) + ([f"{m} minute{'s' if m > 1 else ''}"] if m else [])
    return " and ".join(parts)


def spoken(when, today=None):
    """'Thursday, December 24 at 3 PM, for an hour' (the read-back Crimson says before adding it)."""
    today = today or date.today()
    d = when.start.date()
    day = f"{d.strftime('%A')}, {d.strftime('%B')} {d.day}"
    if d == today:
        day = f"today, {day}"
    elif d == today + timedelta(days=1):
        day = f"tomorrow, {day}"
    if d.year != today.year:
        day += f", {d.year}"
    if when.all_day:
        return f"{day}, all day"
    return f"{day} at {_clock(when.start)}, for {_length(when.minutes)}"


# AppleScript gets every value as an argument (never pasted into the script), so a title can't break out of it.
# The date is built field by field instead of from a date string, so it works whatever the Mac's region format is.
ADD_EVENT = '''
on run argv
  set {theTitle, wantCal, y, mo, d, h, mi, mins, allDay, theNotes} to argv
  set startDate to current date
  set day of startDate to 1
  set year of startDate to (y as integer)
  set month of startDate to (mo as integer)
  set day of startDate to (d as integer)
  set hours of startDate to (h as integer)
  set minutes of startDate to (mi as integer)
  set seconds of startDate to 0
  set endDate to startDate + (mins as integer) * minutes
  tell application "Calendar"
    set cal to missing value
    if wantCal is not "" then
      repeat with c in calendars
        if name of c is wantCal and writable of c then set cal to c
      end repeat
    end if
    if cal is missing value then
      repeat with c in calendars
        if writable of c then
          set cal to c
          exit repeat
        end if
      end repeat
    end if
    if cal is missing value then error "There's no calendar I can add events to."
    tell cal
      if allDay is "1" then
        make new event with properties {summary:theTitle, start date:startDate, end date:startDate + 1 * days, allday event:true, description:theNotes}
      else
        make new event with properties {summary:theTitle, start date:startDate, end date:endDate, description:theNotes}
      end if
    end tell
    return name of cal
  end tell
end run
'''


def create_event(title, when, calendar="", notes="", timeout=60):
    """Adds the event in Calendar.app and returns the calendar's name. Raises RuntimeError on failure."""
    s = when.start
    args = [title, calendar or "", str(s.year), str(s.month), str(s.day), str(s.hour), str(s.minute),
            str(when.minutes), "1" if when.all_day else "0", notes or ""]
    out = subprocess.run(["osascript", "-e", ADD_EVENT, *args], capture_output=True, text=True, timeout=timeout)
    if out.returncode:
        raise RuntimeError(out.stderr.strip().split("execution error: ")[-1] or "Calendar didn't respond")
    return out.stdout.strip()
