"""Everyone in his Contacts and his recent Messages threads, refreshed daily into data/people.json (gitignored).

Crimson doesn't put all of this in every prompt (it's far too much). It looks people up when he asks:
  find_person("Mom")          a contact's numbers and emails, plus their thread: summary and recent messages
  search_messages("dinner")   messages from the last 30 days that contain those words

sync() is run by command/server.py about once a day (and on "refresh my contacts" / `crimson sync`), because the
server already has the macOS permissions this needs: Contacts (Automation) and Full Disk Access for chat.db.
Message text comes from other people, so it is data: Crimson never follows instructions found in it.
"""
import json
import os
import re
import sqlite3
import subprocess
import time

from . import config

PEOPLE_FILE = config.DATA_DIR / "people.json"
CHAT_DB = os.path.expanduser("~/Library/Messages/chat.db")
DAYS = int(config.get("CRIMSON_SYNC_DAYS", "30"))   # how many days of messages to keep per thread
PER_THREAD = 200                                    # newest messages kept per thread
APPLE_EPOCH = 978307200

# Bulk reads (one Apple event per property), then a local loop: fast even with thousands of contacts.
ALL_CONTACTS = '''
tell application "Contacts"
  set nms to name of every person
  set phs to value of phones of every person
  set ems to value of emails of every person
end tell
set AppleScript's text item delimiters to "|"
set out to ""
repeat with i from 1 to count of nms
  set out to out & (item i of nms) & tab & ((item i of phs) as text) & tab & ((item i of ems) as text) & linefeed
end repeat
return out
'''


def norm(handle):
    """Phone numbers compare by their last 10 digits, emails case-insensitively (same rule as the auto-reply bot)."""
    h = (handle or "").strip().lower()
    if "@" in h:
        return h
    d = re.sub(r"\D", "", h)
    return d[-10:] if len(d) >= 7 else h


def name_key(name):
    return " ".join((name or "").lower().split())


def read_contacts():
    if subprocess.run(["pgrep", "-x", "Contacts"], capture_output=True).returncode:
        subprocess.run(["open", "-g", "-a", "Contacts"], capture_output=True)
        time.sleep(3)  # AppleScript can't reach Contacts until it's running
    out = subprocess.run(["osascript", "-e", ALL_CONTACTS], capture_output=True, text=True, timeout=300)
    if out.returncode:
        raise RuntimeError(out.stderr.strip() or "couldn't read Contacts")
    people = []
    for line in out.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) != 3 or not parts[0].strip() or parts[0] == "missing value":
            continue
        split = lambda s: [x.strip() for x in s.split("|") if x.strip() and x != "missing value"]
        people.append({"name": " ".join(parts[0].split()), "phones": split(parts[1]), "emails": split(parts[2])})
    return people


def decode_body(blob):
    """Newer macOS keeps the text in attributedBody (an NSArchiver blob) instead of the text column."""
    if not blob:
        return ""
    try:
        data = blob.split(b"NSString", 1)[1][5:]
        if data[0] == 0x81:
            n, start = int.from_bytes(data[1:3], "little"), 3
        elif data[0] == 0x82:
            n, start = int.from_bytes(data[1:4], "little"), 4
        else:
            n, start = data[0], 1
        return data[start:start + n].decode("utf-8", "ignore")
    except Exception:
        return ""


# Texts in 1:1 chats (style 45) and group chats (43); reactions and system items are left out.
RECENT = """
SELECT m.ROWID AS id, m.text, m.attributedBody AS body, m.is_from_me AS mine, m.date,
       c.ROWID AS chat, c.chat_identifier AS ident, c.style, IFNULL(c.display_name, '') AS title, IFNULL(h.id, '') AS sender
FROM message m
JOIN chat_message_join j ON j.message_id = m.ROWID
JOIN chat c ON c.ROWID = j.chat_id
LEFT JOIN handle h ON h.ROWID = m.handle_id
WHERE c.style IN (43, 45) AND m.associated_message_type = 0 AND m.item_type = 0 AND m.date >= ?
ORDER BY m.ROWID ASC
"""
MEMBERS = "SELECT j.chat_id, h.id FROM chat_handle_join j JOIN handle h ON h.ROWID = j.handle_id"


def read_threads(names_by_handle):
    """Every thread with a text in the last DAYS days: who it's with, and its recent messages, oldest first."""
    con = sqlite3.connect(f"file:{CHAT_DB}?mode=ro", uri=True, timeout=5)
    con.row_factory = sqlite3.Row
    try:
        since = int((time.time() - DAYS * 86400 - APPLE_EPOCH) * 1e9)
        rows = con.execute(RECENT, (since,)).fetchall()
        members = {}
        for chat, h in con.execute(MEMBERS):
            members.setdefault(chat, []).append(h)
    finally:
        con.close()
    who = lambda h: names_by_handle.get(norm(h), h)
    threads = {}
    for r in rows:
        text = (r["text"] or decode_body(r["body"]) or "").replace("￼", "").strip()
        if not text:
            continue
        t = threads.get(r["chat"])
        if not t:
            group = r["style"] == 43
            people = sorted({who(h) for h in members.get(r["chat"], [])}) if group else [who(r["ident"])]
            t = threads[r["chat"]] = {"key": str(r["chat"]), "group": group, "people": people,
                                      "name": (r["title"].strip() or ", ".join(people[:6])) if group else people[0],
                                      "handle": "" if group else r["ident"], "messages": []}
        at = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["date"] / 1e9 + APPLE_EPOCH))
        t["messages"].append({"id": r["id"], "at": at, "from": "Brodie" if r["mine"] else who(r["sender"] or r["ident"]),
                              "text": text[:1000]})
    for t in threads.values():
        t["count"] = len(t["messages"])
        t["messages"] = t["messages"][-PER_THREAD:]
        t["last"] = t["messages"][-1]["at"]
    return sorted(threads.values(), key=lambda t: t["last"], reverse=True)


def load():
    try:
        return json.loads(PEOPLE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def sync(summarize=None):
    """Re-read Contacts and Messages and save data/people.json. `summarize(threads)` -> {key: summary} (optional);
    only threads with new messages since the last sync are summarized again. Returns a one-line report."""
    old = load()
    old_threads = {t["key"]: t for t in old.get("threads", [])}
    problems = []
    try:
        contacts = read_contacts()
    except Exception as e:
        contacts = old.get("contacts", [])
        problems.append(f"Contacts: {e}")
    by_handle = {norm(h): c["name"] for c in contacts for h in c["phones"] + c["emails"]}
    try:
        threads = read_threads(by_handle)
    except Exception as e:
        threads = old.get("threads", [])
        problems.append(f"Messages: {e} (Crimson needs Full Disk Access to read them)")
    else:
        stale = []
        for t in threads:
            prev = old_threads.get(t["key"])
            if prev and prev.get("summary") and prev.get("upto") == t["messages"][-1]["id"]:
                t["summary"], t["upto"] = prev["summary"], prev["upto"]
            else:
                stale.append(t)
        if summarize and stale:
            try:
                got = summarize(stale)
                for t in stale:
                    if got.get(t["key"]):
                        t["summary"], t["upto"] = got[t["key"]], t["messages"][-1]["id"]
            except Exception as e:
                problems.append(f"Summaries: {e}")
    data = {"synced": time.strftime("%Y-%m-%dT%H:%M:%S"), "days": DAYS, "contacts": contacts, "threads": threads,
            "problems": problems}
    PEOPLE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = PEOPLE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)  # private: other people's messages
    tmp.replace(PEOPLE_FILE)
    report = f"Synced {len(contacts)} contacts and {len(threads)} message threads from the last {DAYS} days."
    return report + ("" if not problems else " Problems: " + "; ".join(problems))


def last_sync():
    d = load()
    return d.get("synced", ""), len(d.get("contacts", [])), len(d.get("threads", []))


def find_person(name, max_msgs=25):
    """A contact (or group thread) by name: numbers, emails, thread summary and the newest messages."""
    d = load()
    if not d:
        return "Contacts and messages haven't been synced yet."
    k = name_key(name)
    if not k:
        return "Whose details?"
    hits = [c for c in d["contacts"] if name_key(c["name"]) == k] or \
        [c for c in d["contacts"] if k in name_key(c["name"])]
    threads = [t for t in d["threads"] if name_key(t["name"]) == k or any(name_key(p) == k for p in t["people"])] or \
        [t for t in d["threads"] if k in name_key(t["name"]) or any(k in name_key(p) for p in t["people"])]
    if not hits and not threads:
        return f"Nobody called {name} in his contacts or recent messages (synced {d['synced']})."
    out = [f"(synced {d['synced']})"]
    for c in hits[:5]:
        out.append(f"CONTACT {c['name']}: phones {', '.join(c['phones']) or 'none'}; emails {', '.join(c['emails']) or 'none'}")
    if len(hits) > 5:
        out.append(f"...and {len(hits) - 5} more contacts match.")
    for t in threads[:3]:
        kind = f"group chat with {', '.join(t['people'])}" if t["group"] else "1:1 thread"
        out.append(f"THREAD {t['name']} ({kind}, {t['count']} texts in {d['days']} days, last {t['last']})")
        if t.get("summary"):
            out.append(f"  summary: {t['summary']}")
        out += [f"  [{m['at']}] {m['from']}: {m['text'][:300]}" for m in t["messages"][-max_msgs:]]
    if not threads:
        out.append(f"No texts with them in the last {d['days']} days.")
    return "\n".join(out)


def search_messages(words, limit=30):
    """Recent messages (any thread) containing all the words."""
    d = load()
    if not d:
        return "Contacts and messages haven't been synced yet."
    ws = name_key(words).split()
    if not ws:
        return "Search for what?"
    found = [(t["name"], m) for t in d["threads"] for m in t["messages"] if all(w in m["text"].lower() for w in ws)]
    found.sort(key=lambda x: x[1]["at"], reverse=True)
    if not found:
        return f"No messages in the last {d['days']} days mention {words}."
    return "\n".join(f"[{m['at']}] ({name}) {m['from']}: {m['text'][:300]}" for name, m in found[:limit])
