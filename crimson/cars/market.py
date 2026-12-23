"""Reads Facebook Marketplace in Crimson's own Chrome window (its own profile; you sign in to Facebook there once
with `crimson cars login`). Read-only: it opens search results and listing pages, nothing else.

A search: one Marketplace search page per query (price, year and mileage filters in the address), scrolled a few
times to load cards. Then each chosen listing's own page: title, price, "About this vehicle" (miles, transmission,
owners, title status), the seller's full description (See more opened), seller info, and up to 8 photos saved
next to it for Claude to look at. Pages load a few seconds apart, like a person scrolling.
"""
import json
import random
import re
import subprocess
import time
import urllib.parse
import urllib.request

from . import store

PROFILE = store.MEDIA / "chrome"
PORT = 9334
FB = "https://www.facebook.com"
PHOTOS = 8


def _has_window():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as r:
            return any(t.get("type") == "page" for t in json.load(r))
    except Exception:
        return False


def chrome(url=FB + "/marketplace/"):
    """Start the car finder's Chrome (or reopen its window) and return the CDP address."""
    if not _has_window():
        PROFILE.mkdir(parents=True, exist_ok=True)
        subprocess.Popen(["open", "-na", "Google Chrome", "--args", f"--user-data-dir={PROFILE}",
                          f"--remote-debugging-port={PORT}", "--no-first-run", "--no-default-browser-check",
                          "--window-size=1300,950", url])
        for _ in range(40):
            if _has_window():
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Chrome didn't start for the car finder.")
    return f"http://127.0.0.1:{PORT}"


def _has_account(ctx):
    """Is this Chrome signed in to Facebook? Only checks that the sign-in cookie is there; never reads it out."""
    return any(c["name"] == "c_user" for c in ctx.cookies(FB))


def signed_in():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        return _has_account(p.chromium.connect_over_cdp(chrome()).contexts[0])


def _to_front():
    """Bring this Chrome forward: Crimson, the clipper and you each have one, and they all look alike."""
    try:
        from AppKit import NSRunningApplication
        pids = subprocess.run(["pgrep", "-f", f"MacOS/Google Chrome --user-data-dir={PROFILE}"],
                              capture_output=True, text=True).stdout.split()
        for pid in pids:
            app = NSRunningApplication.runningApplicationWithProcessIdentifier_(int(pid))
            if app:
                app.activateWithOptions_(3)
    except Exception:
        pass   # the window is still there, just maybe behind another one


def login():
    """Show Facebook's sign-in page in the car finder's Chrome, also when that Chrome was already open."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = p.chromium.connect_over_cdp(chrome(FB + "/login/")).contexts[0]
        if _has_account(ctx):
            return "The car finder is already signed in to Facebook."
        page = next((t for t in ctx.pages if "facebook.com" in t.url), None) or ctx.new_page()
        if "/login" not in page.url:
            page.goto(FB + "/login/", wait_until="domcontentloaded", timeout=45000)
        page.bring_to_front()
    _to_front()
    return ("Sign in to Facebook in the Chrome window that's in front now. It's the car finder's own Chrome, so being "
            "signed in in your normal Chrome doesn't count. You only do this once.")


def _pause(lo=2.5, hi=5.5):
    time.sleep(random.uniform(lo, hi))


def search_url(query, w):
    """Marketplace search address. No location: Facebook uses the one set on your account (change it on
    Marketplace itself, or set "location" to a Marketplace city name like nyc, or its number)."""
    # Facebook's own order (best match). Sorting by newest makes it mix in any car at all.
    q = {"query": query, "category_id": "vehicles", "exact": "false"}
    for key, param in (("min_price", "minPrice"), ("max_price", "maxPrice"), ("max_miles", "maxMileage"),
                       ("min_year", "minYear"), ("max_year", "maxYear")):
        if w.get(key):
            q[param] = str(int(w[key]))
    if w.get("radius_miles"):
        q["radius"] = str(round(int(w["radius_miles"]) * 1.609))   # the address takes kilometers
    loc = str(w.get("location") or "").strip().lower().replace(" ", "")
    base = f"{FB}/marketplace/{urllib.parse.quote(loc)}/search" if loc else f"{FB}/marketplace/search"
    return base + "?" + urllib.parse.urlencode(q)


def _signed_out(page):
    return "/login" in page.url or page.locator('input[name="pass"]').count() > 0


CARD_JS = """() => {
  const out = {};
  const main = document.querySelector('[role="main"]') || document.body;   // not the notifications list
  for (const a of main.querySelectorAll('a[href*="/marketplace/item/"]')) {
    const m = a.getAttribute('href').match(/item\\/(\\d+)/);
    if (!m || out[m[1]]) continue;
    out[m[1]] = {id: m[1], card: a.innerText.split('\\n').map(s => s.trim()).filter(Boolean)};
  }
  return Object.values(out);
}"""


def _num(s):
    m = re.search(r"\$?([\d,]+(?:\.\d+)?)\s*([kK])?", s or "")
    if not m:
        return None
    n = float(m.group(1).replace(",", ""))
    return int(n * 1000 if m.group(2) else n)


def parse_card(c):
    """Card lines look like: $8,500 | ($9,000 was) | 2016 Honda Civic Touring | Yorktown Heights, NY | 117K miles"""
    badges = {"just listed", "pending", "sold", "sponsored", "price drop"}
    lines = [l for l in c["card"] if l.lower() not in badges]
    prices = [l for l in lines if re.fullmatch(r"\$[\d,]+|FREE|Free", l)]
    rest = [l for l in lines if l not in prices]
    miles = next((l for l in rest if re.fullmatch(r"[\d.,]+\s*k?\s*(miles?|km)\b.*", l, re.I)), "")
    rest = [l for l in rest if l != miles]
    title = rest[0] if rest else ""
    year = re.match(r"(19|20)\d\d", title)
    return {"id": c["id"], "url": f"{FB}/marketplace/item/{c['id']}/", "title": title,
            "price": _num(prices[0]) if prices else None,
            "was": _num(prices[1]) if len(prices) > 1 else None,
            "place": rest[1] if len(rest) > 1 else "", "miles": _num(miles) if miles else None,
            "year": int(year.group(0)) if year else None}


def _read_search(page, query, w, scrolls=4):
    page.goto(search_url(query, w), wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3500)
    out = _signed_out(page)
    if out and not w.get("location"):   # signed out, Facebook guesses a city, often the wrong one
        raise PermissionError("Facebook isn't signed in, so I don't know where to search. Run: crimson cars login "
                              "(or set a city: crimson cars set location spokane)")
    if out and not page.evaluate(CARD_JS):
        raise PermissionError("Facebook wants a sign-in. Run: crimson cars login")
    # Read after every scroll: Facebook takes cards off the page once they're scrolled past.
    found = {c["id"]: c for c in page.evaluate(CARD_JS)}
    for _ in range(scrolls):
        page.mouse.wheel(0, random.randint(1300, 1900))
        _pause(1.5, 3)
        for c in page.evaluate(CARD_JS):
            found.setdefault(c["id"], c)
    cars = {}
    for c in map(parse_card, found.values()):   # dealers post the same car several times: keep the first
        cars.setdefault((c["title"].lower(), c["price"], c["place"]), c)
    return list(cars.values())


LISTING_JS = """() => {
  const main = document.querySelector('[role="main"]') || document.body;
  let text = main.innerText;
  for (const stop of ["Today's picks", "Send seller a message", "Similar items", "Sponsored", "\\nAd\\n"]) {
    const i = text.indexOf(stop);
    if (i > 200) text = text.slice(0, i);
  }
  const seen = new Set(), photos = [];
  for (const img of document.querySelectorAll('img[alt^="Product photo of"]')) {
    if (!seen.has(img.src)) { seen.add(img.src); photos.push(img.src); }
  }
  return {text, photos};
}"""


def _read_listing(page, item, folder):
    page.goto(item["url"], wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(3000)
    if _signed_out(page) and not page.locator('img[alt^="Product photo of"]').count():
        raise PermissionError("Facebook wants a sign-in. Run: crimson cars login")
    # clicked from inside the page: signed out, a sign-in box can cover the button
    page.evaluate("""() => [...document.querySelectorAll('[role="main"] [role="button"], [role="dialog"] [role="button"]')]
        .filter(b => b.innerText.trim() === 'See more').forEach(b => b.click())""")
    page.wait_for_timeout(800)
    got = page.evaluate(LISTING_JS)
    text = re.sub(r"\s*See (more|less)\s*\n", "\n", got["text"]).strip()
    if "This listing is no longer available" in text or "isn't available" in text[:300]:
        return None
    folder.mkdir(parents=True, exist_ok=True)
    photos = []
    for i, src in enumerate(got["photos"][:PHOTOS]):
        try:
            with urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": "Mozilla/5.0"}), timeout=20) as r:
                f = folder / f"photo{i + 1}.jpg"
                f.write_bytes(r.read())
                photos.append(f.name)
        except Exception:
            pass
    (folder / "listing.txt").write_text(text)
    return {**item, "text": text[:8000], "photos": photos, "photo_count": len(got["photos"]),
            "facts": facts(text)}


def facts(text):
    """The parts of "About this vehicle" worth a quick look, pulled from the page text."""
    f = {}
    m = re.search(r"Driven ([\d,]+) (miles|km)", text)
    if m:
        f["miles"] = int(m.group(1).replace(",", ""))
    for key, pat in (("transmission", r"(Automatic|Manual) transmission"), ("owners", r"(\d+) owners?"),
                     ("title", r"(Clean|Salvage|Rebuilt|Lien)\w* title"), ("listed", r"Listed (.+?) in "),
                     ("fuel", r"Fuel type: (\w+)")):
        m = re.search(pat, text, re.I)
        if m:
            f[key] = m.group(1)
    if re.search(r"significant damage", text, re.I):
        f["damage"] = re.search(r"[^\n]*significant damage[^\n]*", text, re.I).group(0)
    if "paid off" in text:
        f["paid_off"] = True
    return f


def gather(queries, w, pick, folder, on_item=None):
    """Search every query, let pick(cards) choose which to open, then read those listings."""
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.connect_over_cdp(chrome())
        ctx = b.contexts[0] if b.contexts else b.new_context()
        page = ctx.new_page()
        try:
            cards = {}
            for q in queries:
                for c in _read_search(page, q, w):
                    cards.setdefault(c["id"], {**c, "query": q})
                store.log("searched", query=q, cards=len(cards))
                _pause()
            chosen = pick(list(cards.values()))
            out = []
            for item in chosen:
                try:
                    got = _read_listing(page, item, folder / item["id"])
                except PermissionError:
                    raise
                except Exception as e:
                    store.log("listing_failed", id=item["id"], error=str(e)[:200])
                    got = None
                if got:
                    out.append(got)
                    if on_item:
                        on_item(got)
                _pause()
            return len(cards), out
        finally:
            page.close()
