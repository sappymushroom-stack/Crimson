"""Runs a car search start to finish, and watch mode.

search(): what to search -> Marketplace results -> Claude picks the promising ones -> each listing read in full
and rated (ratings run while the next pages load) -> results.json + report.html in data/cars/searches/<id>/,
opened in your browser, and a notification with the best one. Listings already rated at the same price aren't
opened again: their old rating is reused.
run_forever(): the server runs this. With watch on, the search re-runs every watch_hours (8 AM-10 PM) and tells
you about new listings rated alert_at or higher.
"""
import html
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from . import judge, market, store, wants

_job = {"running": False, "step": "", "started": 0}
_lock = threading.Lock()


def notify(text):
    subprocess.run(["osascript", "-e", "on run a", "-e", 'display notification (item 1 of a) with title "Crimson Cars"',
                    "-e", "end run", text[:200]], capture_output=True, timeout=10)


def _fits_card(c, w):
    if c.get("price") is not None:
        if w.get("max_price") and c["price"] > w["max_price"]:
            return False
        if w.get("min_price") and c["price"] < w["min_price"]:
            return False
    if c.get("miles") and w.get("max_miles") and c["miles"] > w["max_miles"]:
        return False
    if c.get("year") and ((w.get("min_year") and c["year"] < w["min_year"]) or
                          (w.get("max_year") and c["year"] > w["max_year"])):
        return False
    return True


def search(open_report=True):
    w = store.wants()
    if not w.get("cars") and not w.get("queries"):
        raise ValueError("I don't know what car you want yet. Run: crimson cars new")
    s = store.settings()
    folder = store.new_search_dir()
    seen = store.read(store.SEEN, {})
    _job["step"] = "picking searches"
    queries = w.get("queries") or judge.queries(w)
    store.log("search_start", wants=w, queries=queries)
    reused, rated = [], []
    pool = ThreadPoolExecutor(max_workers=3)
    futures = []

    def pick(cards):
        cards = [c for c in cards if _fits_card(c, w)]
        fresh = []
        for c in cards:
            old = seen.get(c["id"])
            if old and old.get("price") == c.get("price") and old.get("rating") and old.get("wants") == w:
                reused.append({**old, "still_listed": True})
            else:
                fresh.append(c)
        _job["step"] = f"choosing from {len(fresh)} new listings"
        return judge.pick(w, fresh, s["per_search"]) if fresh else []

    def rate(item):
        try:
            r = judge.rate(w, item, folder / item["id"])
        except Exception as e:
            store.log("rate_failed", id=item["id"], error=str(e)[:200])
            r = {"rating": 0, "verdict": "couldn't rate", "summary": str(e)[:200]}
        done = {**{k: item.get(k) for k in ("id", "url", "title", "price", "was", "place", "miles", "year", "facts",
                                            "photos", "query")}, **r, "folder": folder.name, "wants": w,
                "at": datetime.now().isoformat(timespec="seconds")}
        rated.append(done)
        _job["step"] = f"rated {len(rated)}"
        return done

    def on_item(item):
        futures.append(pool.submit(rate, item))

    _job["step"] = "searching Marketplace"
    total, _ = market.gather(queries, w, pick, folder, on_item=on_item)
    for f in futures:
        f.result()
    pool.shutdown()
    for r in rated:
        if r.get("rating"):
            seen[r["id"]] = r
    store.write(store.SEEN, seen)
    results = sorted(rated + reused, key=lambda r: (-(r.get("rating") or 0), r.get("price") or 0))
    store.write(folder / "results.json", {"wants": w, "queries": queries, "found": total, "results": results,
                                          "at": datetime.now().isoformat(timespec="seconds")})
    (folder / "report.html").write_text(report_html(w, queries, total, results))
    store.set_setting(last_run=time.time())
    store.log("search_done", found=total, rated=len(rated), reused=len(reused))
    if open_report:
        subprocess.run(["open", str(folder / "report.html")])
    return folder, results, total


def best_line(results):
    top = [r for r in results if r.get("rating")]
    if not top:
        return "Nothing worth rating turned up."
    b = top[0]
    return f"Best: {b['title']} for ${b.get('price') or '?'}, rated {b['rating']}/10 ({b.get('verdict', '')})."


def in_background(open_report=True):
    with _lock:
        if _job["running"]:
            return False
        _job.update(running=True, step="starting", started=time.time())

    def go():
        try:
            folder, results, total = search(open_report)
            notify(f"Read {len(results)} of {total} listings. {best_line(results)}")
        except Exception as e:
            store.log("search_failed", error=str(e)[:300])
            notify(f"Car search stopped: {str(e)[:150]}")
            _job["error"] = str(e)[:300]
        finally:
            _job.update(running=False, step="")
    threading.Thread(target=go, daemon=True).start()
    return True


def status():
    w = store.wants()
    s = store.settings()
    out = [f"Looking for: {wants.describe(w)}."]
    if _job["running"]:
        out.append(f"A search is running now ({_job['step']}, {int(time.time() - _job['started']) // 60} min in).")
    elif _job.get("error"):
        out.append(f"The last search failed: {_job['error']}")
    out.append(f"Watch mode is {'on, every ' + str(s['watch_hours']) + ' hours' if s['watch'] else 'off'}.")
    last = store.latest_search()
    if last:
        data = store.read(last / "results.json", {})
        res = [r for r in data.get("results", []) if r.get("rating")]
        out.append(f"Last search {data.get('at', '')[:16].replace('T', ' ')}: {data.get('found', 0)} listings found, "
                   f"{len(res)} rated. Top ones:")
        for i, r in enumerate(res[:5], 1):
            flags = "; ".join(r.get("red_flags", [])[:2])
            out.append(f"{i}. {r['title']}, ${r.get('price') or '?'}, {r.get('miles') or (r.get('facts') or {}).get('miles') or '?'} miles, "
                       f"{r.get('place', '')}: {r['rating']}/10, {r.get('verdict', '')}. {r.get('summary', '')}"
                       f"{' Watch out: ' + flags if flags else ''}")
    else:
        out.append("No searches yet.")
    return "\n".join(out)


def open_report():
    last = store.latest_search()
    if not last:
        return False
    subprocess.run(["open", str(last / "report.html")])
    return True


def run_forever():
    while True:
        try:
            s = store.settings()
            hour = datetime.now().hour
            due = time.time() - s["last_run"] > s["watch_hours"] * 3600
            if s["watch"] and due and 8 <= hour < 22 and store.wants() and not _job["running"]:
                _watch_once(s)
        except Exception as e:
            store.log("watch_failed", error=str(e)[:300])
        time.sleep(600)


def _watch_once(s):
    with _lock:
        if _job["running"]:
            return
        _job.update(running=True, step="watch", started=time.time())
    try:
        folder, results, _ = search(open_report=False)
        new = [r for r in results if not r.get("still_listed") and (r.get("rating") or 0) >= s["alert_at"]]
        if new:
            b = new[0]
            notify(f"{len(new)} new good one{'s' if len(new) > 1 else ''}: {b['title']} ${b.get('price') or '?'}, "
                   f"{b['rating']}/10. Say: Crimson, show me the cars.")
    finally:
        _job.update(running=False, step="")


# ---- the report page
def _color(r):
    n = r.get("rating") or 0
    return "#2ecc71" if n >= 8 else "#f1c40f" if n >= 6 else "#e67e22" if n >= 4 else "#e74c3c"


def _li(items):
    return "".join(f"<li>{html.escape(str(x))}</li>" for x in items or [])


def report_html(w, queries, total, results):
    e = html.escape
    cards = []
    for r in results:
        pic = f'<img src="../{e(r["folder"])}/{e(r["id"])}/{e(r["photos"][0])}">' if r.get("photos") else '<div class="nopic">no photo</div>'
        fair = r.get("fair_price") or []
        fair_s = f"Fair price (estimate): ${fair[0]:,}-${fair[1]:,}" if len(fair) == 2 and all(
            isinstance(x, (int, float)) for x in fair) else ""
        offer = f" · open around ${int(r['offer']):,}" if isinstance(r.get("offer"), (int, float)) and r["offer"] else ""
        facts = r.get("facts") or {}
        meta = " · ".join(str(x) for x in (
            f"${r['price']:,}" if r.get("price") else "", f"(was ${r['was']:,})" if r.get("was") else "",
            f"{(facts.get('miles') or r.get('miles')):,} mi" if (facts.get('miles') or r.get('miles')) else "",
            facts.get("title", "") and f"{facts['title']} title", facts.get("owners", "") and f"{facts['owners']} owners",
            facts.get("transmission", ""), r.get("place", ""), facts.get("listed", "") and f"listed {facts['listed']}") if x)
        cards.append(f"""<div class="car">
 <a class="pic" href="{e(r.get('url', ''))}" target="_blank">{pic}</a>
 <div class="body">
  <div class="top"><span class="score" style="background:{_color(r)}">{r.get('rating') or '?'}</span>
   <div><a class="title" href="{e(r.get('url', ''))}" target="_blank">{e(r.get('title', ''))}</a>
   <div class="meta">{e(meta)}</div></div></div>
  <div class="verdict">{e(str(r.get('verdict', '')).upper())}{' · seen before' if r.get('still_listed') else ''}
   <span class="fair">{e(fair_s + offer)}</span></div>
  <p>{e(r.get('summary', ''))}</p>
  <div class="cols">
   <div><h4>Good</h4><ul>{_li(r.get('good'))}</ul></div>
   <div><h4>Red flags</h4><ul class="bad">{_li(r.get('red_flags'))}</ul></div>
   <div><h4>Ask the seller</h4><ul>{_li(r.get('ask_seller'))}</ul></div>
  </div>
  <p class="photos"><b>Photos:</b> {e(r.get('photo_notes', ''))}</p>
  <p class="fit"><b>Fit:</b> {e(r.get('fit_note', ''))}</p>
 </div></div>""")
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>Crimson Cars: {e(w.get('cars', 'search'))}</title>
<style>
body{{background:#0b0607;color:#eee;font:15px/1.45 -apple-system,Helvetica,sans-serif;margin:0;padding:28px}}
h1{{color:#ff2a3d;font-weight:600;margin:0 0 4px}} .sub{{color:#aaa;margin-bottom:24px}}
.car{{display:flex;gap:20px;background:#160b0d;border:1px solid #3a1418;border-radius:12px;padding:16px;margin-bottom:16px}}
.pic img,.nopic{{width:260px;height:195px;object-fit:cover;border-radius:8px;background:#222;display:flex;align-items:center;justify-content:center;color:#777}}
.body{{flex:1;min-width:0}} .top{{display:flex;gap:12px;align-items:center}}
.score{{font-size:26px;font-weight:700;color:#111;width:52px;height:52px;border-radius:50%;display:flex;align-items:center;justify-content:center;flex:none}}
.title{{color:#fff;font-size:18px;font-weight:600;text-decoration:none}} .title:hover{{color:#ff2a3d}}
.meta{{color:#aaa;font-size:13px}} .verdict{{margin:10px 0 4px;color:#ff6b78;font-weight:600;letter-spacing:.5px}}
.fair{{color:#ccc;font-weight:400;margin-left:10px;letter-spacing:0}}
.cols{{display:grid;grid-template-columns:repeat(3,1fr);gap:14px}} h4{{margin:6px 0;color:#ddd}}
ul{{margin:0;padding-left:18px;color:#ccc}} ul.bad{{color:#ffb3b3}} .photos,.fit{{color:#bbb;font-size:14px;margin:8px 0 0}}
</style></head><body>
<h1>{e(w.get('cars', 'Car search'))}</h1>
<div class="sub">{e(wants.describe(w))}<br>Searched: {e(', '.join(queries))} · {total} listings found · {len(results)} rated ·
{datetime.now().strftime('%b %d, %I:%M %p')}. Fair prices are Claude's estimates, not quotes. Always see it in person and get it inspected.</div>
{''.join(cards) or '<p>No listings matched.</p>'}
</body></html>"""
