"""Puts a client's finished website online with Netlify, and takes it down again. Only when he runs the command.

.env: NETLIFY_TOKEN, a personal access token (app.netlify.com > User settings > Applications > Personal access tokens).
Netlify's free plan has 300 credits a month and each publish uses 15 (about 20 publishes a month across all clients),
plus a little for visitors. Sites live at https://<name>.netlify.app until the client's own domain is pointed at them.
"""
import io
import re
import time
import zipfile

import requests

from crimson import config

from . import maker, store

API = "https://api.netlify.com/api/v1"
# Netlify's load balancer, for a domain's main (@) A record. www gets a CNAME to the site's netlify.app name.
NETLIFY_IP = "75.2.60.5"


def _h(**more):
    if not config.has("NETLIFY_TOKEN"):
        raise RuntimeError("Add NETLIFY_TOKEN to .env first (see crimson/leads/SETUP.md).")
    return {"Authorization": f"Bearer {config.get('NETLIFY_TOKEN')}", **more}


def _call(method, path, **kw):
    r = requests.request(method, API + path, timeout=kw.pop("timeout", 60), **kw)
    if r.status_code >= 400:
        raise RuntimeError(f"Netlify said {r.status_code}: {r.text[:200]}")
    return r.json() if r.content else {}


def check():
    me = _call("GET", "/user", headers=_h())
    return f"Netlify works (signed in as {me.get('full_name') or me.get('email') or 'you'})."


def _open_to_visitors(site_id):
    """Netlify starts new sites private (visitors get its login page). Open this one site's production pages; the
    account's own default stays as he has it."""
    _call("PATCH", f"/sites/{site_id}", headers=_h(), json={"sso_login": True, "sso_login_context": "non_production"})


def _seen_by_strangers(url, html):
    """Fetch the page with no sign-in, as a visitor would. Raises if they'd get anything but the site."""
    title = re.search(r"<title[^>]*>.*?</title>", html, re.S | re.I)
    want, code = title.group(0) if title else html[-200:], "no answer"
    for _ in range(10):
        try:
            r = requests.get(url, timeout=20, headers={"Cache-Control": "no-cache"})
            code = r.status_code
            if code == 200 and want in r.content.decode("utf-8", "replace"):
                return
        except requests.RequestException as e:
            code = type(e).__name__
        time.sleep(3)
    raise RuntimeError(f"It's uploaded, but visitors can't see it yet ({code}) at {url}. Don't send that link. In Netlify, open the site, "
                       "then Project configuration > General > Visitor access > Project visibility, make it public, and publish again.")


def _zip(x, preview=False):
    f, buf = maker.folder(x), io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(f / "index.html", "index.html")
        for name in maker.photos(x):
            z.write(f / "photos" / name, f"photos/{name}")
        if preview:   # a draft for the owner's eyes: keep it out of Google
            z.writestr("_headers", "/*\n  X-Robots-Tag: noindex, nofollow\n")
        else:
            z.writestr("robots.txt", "User-agent: *\nAllow: /\n")
    return buf.getvalue()


def _slug(x):
    s = re.sub(r"[^a-z0-9]+", "-", f"{x['name']} {x['area'].split(',')[0]}".lower()).strip("-")
    return s[:50].strip("-") or f"site-{x['id']}"


def publish(lead_id, anyway=False, preview=False):
    """Put the site online (or update it). preview: a draft link to text the owner, hidden from Google, blanks allowed.
    Returns the address."""
    x = store.get(lead_id)
    if not x or not (maker.folder(x) / "index.html").exists():
        raise RuntimeError("There's no website built for that one yet.")
    if store.is_blocked(x) or x["status"] == "optout":
        raise RuntimeError(f"{x['name']} asked not to be contacted; not publishing.")
    if preview and (x.get("live") or {}).get("published") and not x["live"].get("preview"):
        raise RuntimeError("Their real site is already live at that address; a preview would replace it.")
    gaps = maker.blanks(x)
    if gaps and not anyway and not preview:
        raise RuntimeError("These details are still blank on the site: " + ", ".join(gaps[:8])
                           + ". Fill them (crimson leads change ID \"...\") or publish anyway with --anyway.")
    live = dict(x.get("live") or {})
    if not live.get("site_id"):
        name = _slug(x)
        for tries in range(4):
            try:
                site = _call("POST", "/sites", headers=_h(), json={"name": name if tries == 0 else f"{name}-{int(time.time()) % 100000}"})
                break
            except RuntimeError as e:
                if "422" not in str(e) or tries == 3:   # 422: the name is taken
                    raise
        live.update(site_id=site["id"], url=site.get("ssl_url") or site.get("url"), name=site["name"])
        store.update(lead_id, live=live)   # saved now, so a retry updates this site instead of making another
    deploy = _call("POST", f"/sites/{live['site_id']}/deploys", headers=_h(**{"Content-Type": "application/zip"}),
                   data=_zip(x, preview), timeout=180)
    end = time.time() + 300
    while deploy.get("state") not in ("ready", "error") and time.time() < end:
        time.sleep(3)
        deploy = _call("GET", f"/deploys/{deploy['id']}", headers=_h())
    if deploy.get("state") != "ready":
        raise RuntimeError(f"Netlify didn't finish publishing ({deploy.get('state')}: {deploy.get('error_message') or 'still working'}).")
    _open_to_visitors(live["site_id"])
    _seen_by_strangers(live["url"], (maker.folder(x) / "index.html").read_text(encoding="utf-8"))
    live.update(published=store.now(), deploy=deploy["id"], preview=preview)
    store.update(lead_id, live=live, note=f"{'Preview' if preview else 'Published'} at {live['url']}.")
    store.log("preview" if preview else "published", id=lead_id, url=live["url"])
    return live["url"]


def unpublish(lead_id):
    """Take the site offline (deletes it from Netlify; the files here stay)."""
    x = store.get(lead_id)
    live = (x or {}).get("live") or {}
    if not live.get("site_id"):
        raise RuntimeError("That site isn't online.")
    _call("DELETE", f"/sites/{live['site_id']}", headers=_h())
    store.update(lead_id, live=None, note="Taken offline.")
    store.log("unpublished", id=lead_id)


def domain(lead_id, name):
    """Use the client's own domain. Returns what to put in their domain's DNS settings."""
    x = store.get(lead_id)
    live = (x or {}).get("live") or {}
    if not live.get("site_id"):
        raise RuntimeError("Publish the site first.")
    name = re.sub(r"^https?://|/.*$", "", name.strip().lower()).removeprefix("www.")
    if not re.fullmatch(r"[a-z0-9-]+(\.[a-z0-9-]+)+", name):
        raise RuntimeError("That doesn't look like a domain, like hillbarbers.com")
    _call("PATCH", f"/sites/{live['site_id']}", headers=_h(), json={"custom_domain": name, "domain_aliases": [f"www.{name}"]})
    store.update(lead_id, live={**live, "domain": name}, note=f"Domain set to {name}.")
    return (f"In {name}'s DNS settings (wherever the domain was bought), add:\n"
            f"  A      @     {NETLIFY_IP}\n  CNAME  www   {live['name']}.netlify.app\n"
            "Remove any other A record for @. It can take up to a day; Netlify adds the https certificate by itself.")
