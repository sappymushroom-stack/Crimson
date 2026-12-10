"""Submitting posted clips to a Whop Content Rewards campaign (user's request, Dec 9 2026: TJR clips → the
"TJR $100,000 Clipping Campaign" run by Reach). The campaign only takes links posted from a linked account
within the last 30 minutes, so the bot submits right after each post.

Runs in Crimson's uploader Chrome (studio.py), which is signed in to Whop. Content Rewards is an app inside
an iframe (<something>.apps.whop.com); we drive that frame: campaign page → (Join, if not joined) →
Submit clip → paste link → tick "I've read the requirements" → Submit clip → confirm on Submissions.
Which campaign: streamers.<name>.whop = {"experience": "exp_…", "campaign": "<uuid>"} in settings.json.
"""
import re

from . import store, studio

APP = "https://whop.com/whop-creators-ugc/{exp}/app/"


def _app_frame(page, exp):
    page.goto(APP.format(exp=exp), wait_until="domcontentloaded", timeout=60000)
    for _ in range(80):
        if "whop.com/login" in page.url or "/oauth" in page.url:
            raise RuntimeError("Signed out of Whop in Crimson's Chrome. Run: crimson clips login, then sign in to whop.com")
        f = next((f for f in page.frames if ".apps.whop.com" in f.url), None)
        if f:
            return f
        page.wait_for_timeout(500)
    raise RuntimeError("Whop's Content Rewards app didn't load.")


def _dismiss(f):
    try:
        f.get_by_text("Not now", exact=True).first.click(timeout=1500)
    except Exception:
        pass


def _video_id(link):
    m = re.search(r"(?:shorts/|v=|youtu\.be/)([\w-]{11})", link)
    return m[1] if m else ""


def submitted(f, base, exp, vid):
    f.goto(f"{base}/c/{exp}/submissions", wait_until="domcontentloaded")
    f.page.wait_for_timeout(5000)
    return vid in f.content()


def submit(link, cfg, dry=False):
    """Submit one posted clip's link to the campaign. dry=True fills the form but doesn't press Submit."""
    from playwright.sync_api import sync_playwright
    exp, campaign = cfg["experience"], cfg["campaign"]
    vid = _video_id(link)
    with sync_playwright() as p:
        b, ctx = studio._browser(p)
        page = ctx.new_page()
        page.set_default_timeout(30000)
        try:
            f = _app_frame(page, exp)
            base = f.url.split("/c/")[0]
            f.goto(f"{base}/c/{exp}/campaigns/{campaign}", wait_until="domcontentloaded")
            page.wait_for_timeout(5000)
            _dismiss(f)
            button = f.get_by_role("button", name="Submit clip").first
            if not button.count() or not button.is_visible():
                join = f.get_by_role("button", name=re.compile(r"^\s*Join", re.I)).first
                if not join.count():
                    raise RuntimeError("No 'Submit clip' or 'Join' button on the campaign page.")
                join.click()   # the user said: if not joined, join and carry on
                page.wait_for_timeout(4000)
                for name in ("Join campaign", "Join", "Confirm", "Continue"):
                    extra = f.locator("[role=dialog]").get_by_role("button", name=name).first
                    if extra.count() and extra.is_visible():
                        extra.click()
                        page.wait_for_timeout(3000)
                        break
                store.log("whop_joined", campaign=cfg.get("name", campaign))
                _dismiss(f)
                button = f.get_by_role("button", name="Submit clip").first
            button.click()
            page.wait_for_timeout(2500)
            box = f.locator("input[aria-label='Clip link']").first
            box.fill(link)
            page.wait_for_timeout(4000)     # it checks the link (linked account, posted < 30 min, not submitted)
            dlg = f.locator("[role=dialog]").filter(has=f.locator("input[aria-label='Clip link']")).first
            check = dlg.locator("input[type=checkbox]").first
            if not check.is_checked():
                check.check(force=True)
            page.wait_for_timeout(800)
            text = dlg.inner_text()
            if "already submitted to this campaign" in text.lower():
                store.log("whop_already_submitted", link=link)
                return {"ok": True, "note": "already submitted"}
            for problem in ("can't be found", "not from one of your", "more than 30 minutes", "invalid"):
                if problem in text.lower() and not dry:
                    raise RuntimeError("Whop refused the link: " + text[:300].replace("\n", " | "))
            if dry:
                page.screenshot(path=str(store.WORK / "whop-dry-run.png"))
                return {"ok": None, "form": text[:800]}
            dlg.get_by_role("button", name="Submit clip").last.click()
            page.wait_for_timeout(6000)
            after = f.locator("[role=dialog]").first.inner_text() if f.locator("[role=dialog]").count() else ""
            ok = submitted(f, base, exp, vid) if vid else False
            store.log("whop_submitted" if ok else "whop_submit_unconfirmed", link=link, campaign=cfg.get("name", campaign),
                      note=after[:200])
            if not ok:
                page.screenshot(path=str(store.WORK / "whop-error.png"))
            return {"ok": ok, "note": after[:300]}
        except Exception:
            try:
                page.screenshot(path=str(store.WORK / "whop-error.png"))
            except Exception:
                pass
            raise
        finally:
            page.close()
