"""What you're looking for: the questions, and turning answers ("15k", "under 120,000 miles") into numbers.

Crimson asks these out loud and passes the answers in the car_search action; `crimson cars new` asks them in
the terminal. Everything is saved in data/cars/wants.json and used for every search until you change it.
"""
import re

from . import store

# (key, question, kind). kind: money, miles, year, int, text
QUESTIONS = [
    ("cars", "What kind of car are you after? A make and model, or a type, like a reliable truck or a cheap commuter.", "text"),
    ("max_price", "What's the most you'll pay?", "money"),
    ("min_price", "Lowest price worth looking at? Super cheap ones are often scams or broken. (Enter to skip)", "money"),
    ("min_year", "Oldest year you'd take? (Enter to skip)", "year"),
    ("max_year", "Newest year? (Enter to skip)", "year"),
    ("max_miles", "Most miles you'd take?", "miles"),
    ("radius_miles", "How far would you drive to get it, in miles? (Enter: whatever Marketplace uses)", "int"),
    ("location", "Search around a different city than your Facebook location? Marketplace city name like nyc, or Enter to skip.", "text"),
    ("transmission", "Automatic, manual, or either?", "text"),
    ("use", "What's it for? Daily driving, work, first car, fun...", "text"),
    ("must_haves", "Anything it has to have? (4x4, third row, CarPlay, good on gas...)", "text"),
    ("deal_breakers", "Deal-breakers? (salvage title, rust, high miles, certain brands...)", "text"),
    ("queries", "What should I type into Marketplace search? Comma separated, like: tacoma, 4runner. (Enter: I'll pick)", "text"),
]


def number(s, kind="int"):
    """'15k' -> 15000, '$12,500' -> 12500, '120k miles' -> 120000, '' -> None."""
    s = str(s or "").strip().lower().replace(",", "")
    m = re.search(r"(\d+(?:\.\d+)?)\s*(k|thousand)?", s)
    if not m:
        return None
    n = float(m.group(1)) * (1000 if m.group(2) else 1)
    if not m.group(2) and ((kind == "money" and n <= 200) or (kind == "miles" and n <= 400)):
        n *= 1000   # "15" for a price or "120" for miles means thousands
    return int(n)


def clean(raw):
    """Answers in, tidy wants out. Unknown keys are dropped; empty answers are left out."""
    kinds = {k: kind for k, _, kind in QUESTIONS}
    w = {}
    for k, v in (raw or {}).items():
        if k not in kinds or v in (None, "", []):
            continue
        if kinds[k] == "text":
            if k == "queries":
                v = [q.strip() for q in (v if isinstance(v, list) else str(v).split(",")) if q.strip()][:5]
                if v:
                    w[k] = v
            elif str(v).strip().lower() not in ("skip", "none", "no", "either", "any", "n/a"):
                w[k] = str(v).strip()[:300]
        else:
            n = number(v, kinds[k])
            if n:
                w[k] = n
    if w.get("location"):
        w["location"] = re.sub(r"[^a-z0-9]", "", w["location"].lower())
    return w


def save(raw, merge=True):
    w = {**(store.wants() if merge else {}), **clean(raw)}
    store.write(store.WANTS, w)
    return w


def ask_in_terminal():
    print("Let's find you a car. Answer what you can; Enter skips a question.\n")
    old = store.wants()
    raw = {}
    for key, q, _ in QUESTIONS:
        had = old.get(key)
        hint = f" [{', '.join(had) if isinstance(had, list) else had}]" if had else ""
        a = input(f"{q}{hint}\n> ").strip()
        raw[key] = a or had
    w = save(raw, merge=False)
    print("\nGot it:", describe(w))
    return w


def describe(w):
    if not w:
        return "nothing yet"
    bits = [w.get("cars", "a car")]
    lo, hi = w.get("min_price"), w.get("max_price")
    if lo or hi:
        bits.append(f"${lo:,}-${hi:,}" if lo and hi else f"under ${hi:,}" if hi else f"from ${lo:,}")
    if w.get("min_year") or w.get("max_year"):
        bits.append(f"years {w.get('min_year', '')}-{w.get('max_year', '')}")
    if w.get("max_miles"):
        bits.append(f"under {w['max_miles']:,} miles")
    if w.get("radius_miles"):
        bits.append(f"within {w['radius_miles']} miles")
    for k in ("transmission", "must_haves", "deal_breakers"):
        if w.get(k):
            bits.append(f"{k.replace('_', ' ')}: {w[k]}")
    if w.get("queries"):
        bits.append("searching " + ", ".join(w["queries"]))
    return "; ".join(bits)
