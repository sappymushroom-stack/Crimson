"""Uploads through YouTube Studio in a real Chrome window: public right away, no API audit needed.

Crimson keeps its own Chrome profile (Application Support/Crimson/clipper/chrome) with remote debugging on a
local port. You sign in to YouTube in it once (`crimson clips login`); after that Playwright drives the same
Chrome: youtube.com/upload, pick the file, title, description, "not made for kids", Public, Publish, and reads
back the video link. If Google signs you out, posting stops and you get a notification to sign in again.
"""
import json
import subprocess
import time
import urllib.request

from . import store

PROFILE = store.MEDIA / "chrome"
PORT = 9333
STUDIO = "https://studio.youtube.com"


def _alive():
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/version", timeout=2) as r:
            return json.load(r).get("Browser")
    except Exception:
        return None


def _has_window():
    """Closing its last window leaves Chrome running on a Mac, and Playwright can't connect to it like that."""
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/json/list", timeout=2) as r:
            return any(t.get("type") == "page" for t in json.load(r))
    except Exception:
        return False


def chrome(url=STUDIO):
    """Start Crimson's uploader Chrome (or reopen its window) and return the CDP address."""
    if not _has_window():
        PROFILE.mkdir(parents=True, exist_ok=True)
        # If this profile is already running, Chrome hands the URL to it, which opens a new window there.
        subprocess.Popen(["open", "-na", "Google Chrome", "--args", f"--user-data-dir={PROFILE}",
                          f"--remote-debugging-port={PORT}", "--no-first-run", "--no-default-browser-check",
                          "--window-size=1300,950", url])
        for _ in range(40):
            if _has_window():
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Chrome didn't start for uploading.")
    return f"http://127.0.0.1:{PORT}"


def _browser(p):
    # is_local: this Chrome is on this Mac, so it reads files off the disk itself. Without it Playwright sends
    # them through the connection and refuses anything over 50 MB (the weekly compilation is about 400).
    b = p.chromium.connect_over_cdp(chrome(), is_local=True)
    return b, (b.contexts[0] if b.contexts else b.new_context())


def login():
    """Open Studio in the uploader Chrome so you can sign in once."""
    chrome(STUDIO)
    return ("Sign in to YouTube in the Chrome window that just opened (pick your clips channel). "
            "You only do this once; then run: crimson clips upload browser")


def signed_in():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b, ctx = _browser(p)
        page = ctx.new_page()
        try:
            page.goto(STUDIO, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(2500)
            return "accounts.google.com" not in page.url and "studio.youtube.com" in page.url
        finally:
            page.close()


def _fill(page, selector, text):
    box = page.locator(selector).first
    box.click()
    page.keyboard.press("Meta+A")
    page.keyboard.press("Backspace")
    box.type(text, delay=5)


def upload(path, title, description, thumb=None, on_step=lambda s: None):
    """Upload one video as Public. Returns (video_id, link)."""
    from playwright.sync_api import sync_playwright
    title = title.replace("<", "").replace(">", "")[:100]
    description = description.replace("<", "").replace(">", "")[:4900]
    with sync_playwright() as p:
        b, ctx = _browser(p)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        try:
            on_step("opening Studio")
            page.goto("https://www.youtube.com/upload", wait_until="domcontentloaded")
            page.wait_for_timeout(2000)
            if "accounts.google.com" in page.url:
                raise RuntimeError("Signed out of YouTube. Run: crimson clips login")
            on_step("sending the file")
            page.locator('input[type="file"]').first.set_input_files(str(path))
            page.locator("#title-textarea #textbox").first.wait_for(state="visible", timeout=120000)
            page.wait_for_timeout(1500)
            on_step("title and description")
            _fill(page, "#title-textarea #textbox", title)
            _fill(page, "#description-textarea #textbox", description)
            if thumb:
                try:
                    page.locator("input#file-loader").first.set_input_files(str(thumb), timeout=8000)
                except Exception:
                    store.log("thumbnail_skipped", why="Studio wouldn't take it (channel may need phone verification)")
            page.locator('tp-yt-paper-radio-button[name="VIDEO_MADE_FOR_KIDS_NOT_MFK"]').first.click()
            for _ in range(3):
                page.locator("#next-button").first.click()
                page.wait_for_timeout(1200)
            on_step("public")
            page.locator('tp-yt-paper-radio-button[name="PUBLIC"]').first.click()
            link = ""
            for sel in ("span.video-url-fadeable a", "a.ytcp-video-info", "ytcp-video-info a"):
                loc = page.locator(sel).first
                if loc.count():
                    link = (loc.get_attribute("href") or "").strip()
                    if link:
                        break
            on_step("waiting for the upload to finish")
            deadline = time.time() + 900
            while time.time() < deadline:   # Publish works mid-upload, but wait so a dropped upload isn't lost
                status = page.locator("ytcp-video-upload-progress").first.inner_text(timeout=5000).lower() \
                    if page.locator("ytcp-video-upload-progress").count() else ""
                if "uploading" not in status or "complete" in status or "checks" in status or "processing" in status:
                    break
                page.wait_for_timeout(3000)
            on_step("publishing")
            page.locator("#done-button").first.click()
            page.wait_for_timeout(4000)
            if not link:
                for sel in ("ytcp-video-share-dialog a", "a[href*='youtu.be'], a[href*='/shorts/']"):
                    loc = page.locator(sel).first
                    if loc.count():
                        link = (loc.get_attribute("href") or "").strip()
                        if link:
                            break
            vid = link.rstrip("/").split("/")[-1].split("=")[-1] if link else ""
            if not vid:   # published but no link: don't fail (a retry would post it twice); stats match by title
                store.log("posted_without_link", title=title)
                return "", ""
            return vid, f"https://youtube.com/shorts/{vid}" if "/shorts/" in link or "youtu.be" in link else link
        except Exception:
            try:
                page.screenshot(path=str(store.WORK / "studio-error.png"))
            except Exception:
                pass
            raise
        finally:
            try:
                page.close()
            except Exception:
                pass


def _condense(text, limit):
    lines = [ln.strip() for ln in text.replace("⁨", "").replace("⁩", "").replace("‎", "").split("\n")]
    keep, prev = [], None
    for ln in lines:
        if ln and ln != prev and len(ln) < 120:
            keep.append(ln)
            prev = ln
    return " | ".join(keep)[:limit]


def analytics(video_ids, limit=1500):
    """{video_id: condensed text of its Studio analytics (overview + engagement)}. Claude reads the numbers."""
    from playwright.sync_api import sync_playwright
    out = {}
    with sync_playwright() as p:
        b, ctx = _browser(p)
        page = ctx.new_page()
        try:
            for vid in video_ids:
                parts = []
                for tab in ("tab-overview", "tab-engagement"):
                    try:
                        page.goto(f"https://studio.youtube.com/video/{vid}/analytics/{tab}/period-default",
                                  wait_until="domcontentloaded", timeout=45000)
                        page.wait_for_timeout(7000)
                        if "accounts.google.com" in page.url:
                            raise RuntimeError("signed out")
                        main = page.locator("#main").first if page.locator("#main").count() else page.locator("body")
                        parts.append(f"[{tab[4:]}] " + _condense(main.inner_text(), limit))
                    except Exception as e:
                        store.log("studio_analytics_failed", video=vid, tab=tab, error=str(e)[:150])
                if parts:
                    out[vid] = "\n".join(parts)
        finally:
            page.close()
    return out
