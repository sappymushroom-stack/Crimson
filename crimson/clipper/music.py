"""Background music from YouTube's own Audio Library: cleared for YouTube, no attribution, no copyright claims.

The director decides per clip whether music helps (and which mood); pick() hands back a track for that mood,
least-used first, preferring the genre asked for. When a mood runs low, fetch() downloads a few more through
Crimson's signed-in uploader Chrome (Studio → Audio Library, filtered to that mood and "Attribution not
required"). Files: Application Support/Crimson/clipper/music/. Index: data/clipper/music.json.
"""
import re

from . import store

MOODS = ["Angry", "Bright", "Calm", "Dark", "Dramatic", "Funky", "Happy", "Inspirational", "Romantic", "Sad"]
GENRES = ["Hip Hop & Rap", "Dance & Electronic", "Cinematic", "Ambient", "Pop", "R&B & Soul", "Rock",
          "Jazz & Blues", "Reggae", "Country & Folk", "Classical"]
SKIP_GENRES = {"Holiday", "Children's"}
DIR = store.MEDIA / "music"
INDEX = store.DATA / "music.json"
PER_MOOD = 4


def library():
    return store.read(INDEX, [])


def _secs(text):
    m = re.match(r"(\d+):(\d\d)", text.strip())
    return int(m[1]) * 60 + int(m[2]) if m else 0


def _channel_music_url(page):
    page.goto("https://studio.youtube.com", wait_until="domcontentloaded")
    try:
        page.wait_for_url(re.compile(r"/channel/UC[\w-]{22}"), timeout=25000)
    except Exception:
        pass
    m = re.search(r"/channel/(UC[\w-]{22})", page.url)
    if not m:
        raise RuntimeError("Couldn't open YouTube Studio (signed out?). Run: crimson clips login")
    return f"https://studio.youtube.com/channel/{m[1]}/music"


def _filter(page, field, value):
    page.locator("ytmus-library-filter input#text-input").click()
    page.wait_for_timeout(700)
    page.locator("tp-yt-paper-item, [role='option']").filter(has_text=re.compile(f"^\\s*{re.escape(field)}\\s*$")).first.click()
    page.wait_for_timeout(1200)
    if value:
        page.locator("ytcp-checkbox-lit, label").filter(has_text=re.compile(f"^\\s*{re.escape(value)}\\s*$")).first.click()
        page.wait_for_timeout(400)
        page.get_by_text("Apply", exact=True).last.click()
    page.wait_for_timeout(2500)


def fetch(mood, n=PER_MOOD, genre=None):
    """Download up to n new no-attribution tracks for this mood (and genre, if given). Returns them."""
    from playwright.sync_api import sync_playwright
    from . import studio
    mood = next((m for m in MOODS if m.lower() == str(mood).lower()), None)
    if not mood:
        raise ValueError(f"Unknown mood. Use one of: {', '.join(MOODS)}")
    DIR.mkdir(parents=True, exist_ok=True)
    have = {t["title"].lower() for t in library()}
    got = []
    with sync_playwright() as p:
        b, ctx = studio._browser(p)
        page = ctx.new_page()
        page.set_default_timeout(45000)
        try:
            url = _channel_music_url(page)
            for attempt in range(3):   # Studio is sometimes slow to draw the library
                page.goto(url, wait_until="domcontentloaded")
                try:
                    page.locator("ytmus-library-row").first.wait_for(timeout=30000)
                    break
                except Exception:
                    if attempt == 2:
                        raise
            _filter(page, "Mood", mood)
            _filter(page, "Attribution not required", None)
            if genre in GENRES:
                try:
                    _filter(page, "Genre", genre)
                except Exception as e:   # label not found: go with mood only
                    store.log("music_genre_filter_skipped", genre=genre, error=str(e)[:120])
                    page.keyboard.press("Escape")
                    page.wait_for_timeout(800)
            rows = page.locator("ytmus-library-row")
            for i in range(min(rows.count(), 40)):
                if len(got) >= n:
                    break
                r = rows.nth(i)
                title = r.locator("#title").inner_text().strip()
                g, md = r.locator("#genre").inner_text().strip(), r.locator("#mood").inner_text().strip()
                text = r.inner_text()
                secs = _secs(next((ln for ln in text.split("\n") if re.fullmatch(r"\d+:\d\d", ln.strip())), "0:00"))
                if title.lower() in have or g in SKIP_GENRES or md != mood or secs < 50:
                    continue
                if "no attribution is required" not in (r.text_content() or "").lower():   # on top of the filter
                    continue
                r.hover()
                page.wait_for_timeout(300)
                with page.expect_download(timeout=90000) as d:
                    r.get_by_text("Download", exact=True).first.click()
                safe = re.sub(r"[^\w\- ]", "", title)[:60].strip() or f"track{i}"
                path = DIR / f"{safe}.mp3"
                d.value.save_as(str(path))
                artist = r.locator("ytcp-hover-anchor").first.inner_text().strip() if r.locator("ytcp-hover-anchor").count() else ""
                t = {"title": title, "artist": artist, "genre": g, "mood": md, "seconds": secs, "file": str(path),
                     "used": 0, "added": store.now()}
                got.append(t)
                have.add(title.lower())
        finally:
            page.close()
    with store.locked(INDEX, []) as lib:
        lib.extend(got)
    store.log("music_fetched", mood=mood, genre=genre, tracks=[t["title"] for t in got])
    return got


def pick(mood, genre=None, avoid=()):
    """A track for this mood: least used first, the asked-for genre preferred. Fetches more if the mood is thin."""
    mood = next((m for m in MOODS if m.lower() == str(mood).lower()), None)
    if not mood:
        return None
    pool = [t for t in library() if t["mood"] == mood and t["title"] not in avoid]
    if len([t for t in pool if t["used"] < 3]) < 2 or (genre and not any(t["genre"] == genre for t in pool)):
        try:
            fetch(mood, genre=genre if genre in GENRES else None)
        except Exception as e:
            store.log("music_fetch_failed", mood=mood, error=str(e)[:200])
        pool = [t for t in library() if t["mood"] == mood and t["title"] not in avoid]
    if not pool:
        return None
    pool.sort(key=lambda t: (t["genre"] != genre, t["used"]))
    return pool[0]


def mark_used(title):
    with store.locked(INDEX, []) as lib:
        for t in lib:
            if t["title"] == title:
                t["used"] += 1
