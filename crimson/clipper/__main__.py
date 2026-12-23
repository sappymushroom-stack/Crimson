"""Clipper bot from the terminal:  .venv/bin/python -m crimson.clipper <command>   (or: crimson clips <command>)

  status                 what it's doing, what's waiting, what's trending, the last review
  scout                  scan what's going viral this week (YouTube, Instagram if possible)
  make [streamer] [url]  mine a fresh stream (or that video) and make up to 3 Shorts now (takes a while)
  long                   build this week's long-form video now
  list                   the queue
  show [id]              open a clip in QuickTime (no id: the next one waiting for your OK)
  approve [id] [--now]   OK it (posts at the next posting time, or right away with --now)
  reject [id]            turn it down
                         ids come from 'list'; the end is enough: 'show 1' = 20261208-141411-1
  stats                  refresh our view counts now
  learn                  run the weekly review now
  auto on|off            post on its own / ask first
  pause | resume         stop or restart the bot
  per-day N              Shorts a day
  channel <url>          your channel (so it can read its own views)
  upload browser|api|manual   browser: Crimson uploads in its own Chrome (public right away; run login once)
                         api: YouTube API (private until Google's audit); manual: hand each video to you
  login                  sign in to YouTube in Crimson's uploader Chrome (once)
  post-on-approve on|off post the moment you approve, instead of at the next posting time
  music on|off           royalty-free Audio Library tracks under clips (off by default)
  connect                sign in to YouTube (one time; see crimson/clipper/SETUP.md)
  streamers              list the streamers and where it looks for their streams
  streamer add "Name" <url> [search words] | streamer off "Name" | streamer on "Name"
  tick                   run the scheduler once
"""
import sys

from . import bot, learn, scout, store, youtube


def _id(args):
    rest = [a for a in args[1:] if not a.startswith("--")]
    return rest[0] if rest else None


def _none(args):
    if not _id(args):
        return "Nothing waiting."
    try:
        item = bot.find(_id(args), ("approved", "posted", "sent_manual", "rejected", "failed"))
    except ValueError as e:
        return str(e)
    said = {"approved": "is already approved; it goes out at the next posting time",
            "posted": "is already posted", "sent_manual": "was already handed to you to upload",
            "rejected": "was turned down", "failed": "failed to post (see logs/clipper.log)"}
    if item:
        return f"{item['id']} ('{item['title']}') {said.get(item['status'], 'is ' + item['status'])}."
    return f"No clip with id '{_id(args)}'. See 'crimson clips list'."


def _streamer(args):
    s = store.settings()["streamers"]
    if not args:
        for n, c in s.items():
            print(f"{'on ' if c.get('on', True) else 'off'} {n}: {', '.join(c['sources'])}")
        return
    op, name = args[0], args[1] if len(args) > 1 else ""
    if op == "add" and len(args) >= 3:
        cur = s.get(name, {"sources": [], "search": name.lower(), "credit": args[2], "weight": 1.0, "on": True})
        cur["sources"] = sorted(set(cur["sources"] + [args[2]]))
        if len(args) > 3:
            cur["search"] = " ".join(args[3:])
        s[name] = cur
    elif op in ("on", "off") and name in s:
        s[name]["on"] = op == "on"
    elif op == "remove" and name in s:
        del s[name]
    else:
        sys.exit('Usage: streamer add "Name" <url> [search words] | streamer on|off|remove "Name"')
    store.set_setting(streamers=s)
    _streamer([])


def main(args):
    cmd = args[0] if args else "status"
    if cmd == "status":
        print(bot.status())
    elif cmd == "scout":
        t = scout.scan()
        print(t["summary"])
        for n, v in t["streamers"].items():
            print(f"\n{n}: {v.get('summary', '')}")
            for e in v["top"][:5]:
                print(f"  {e['views']:>11,}  {e['title'][:80]}")
    elif cmd == "make":
        url = args[-1] if len(args) > 1 and args[-1].startswith("http") else None
        who = " ".join(args[1:-1] if url else args[1:]) or None
        for item in bot.make_shorts(who, url=url):
            print(f"Made '{item['title']}' ({item['seconds']}s, score {item.get('score')}): {item['file']}\n  {item['why']}")
    elif cmd == "long":
        item = bot.make_long()
        print(f"Made '{item['title']}' ({item['seconds'] / 60:.1f} min): {item['file']}\n\n{item['description']}")
    elif cmd == "list":
        for i in store.queue()[-30:]:
            v = f", {i['views']:,} views" if i.get("views") is not None else ""
            print(f"{i['status']:<12} {i.get('kind', ''):<5} {i['id']:<22} {i['title'][:60]}{v}")
    elif cmd == "show":
        item = bot.show(item_id=_id(args))
        print(f"Opened {item['id']}: '{item['title']}'.\n\n{item['description']}" if item else _none(args))
    elif cmd == "approve":
        item = bot.approve(item_id=_id(args), background=False)
        if not item:
            sys.exit(_none(args))
        if bot.post_now("--now" in args):
            print(f"Posting '{item['title']}' ({bot.mode()} mode)...")
            bot.publish(item["id"])
            print(f"Done: '{item['title']}' ({bot.mode()} mode).")
        else:
            print(f"Approved {item['id']}: '{item['title']}'. It goes out at the next posting time.")
    elif cmd == "reject":
        item = bot.reject(item_id=_id(args))
        print(f"Turned down {item['id']}: '{item['title']}'." if item else _none(args))
    elif cmd == "stats":
        print(learn.sync_stats())
    elif cmd == "learn":
        print(learn.review(force=True))
    elif cmd == "auto" and args[1:2] in (["on"], ["off"]):
        store.set_setting(auto=args[1] == "on")
        print("Auto posting is", args[1])
    elif cmd in ("pause", "resume"):
        store.set_setting(enabled=cmd == "resume")
        print("Clipper", "paused" if cmd == "pause" else "running")
    elif cmd == "per-day" and args[1:2] and args[1].isdigit():
        store.set_setting(shorts_per_day=max(1, min(int(args[1]), 8)))
        print("Shorts a day:", store.settings()["shorts_per_day"])
    elif cmd == "channel" and args[1:2]:
        store.set_setting(channel_url=args[1].rstrip("/"))
        print("Channel set:", args[1])
    elif cmd == "login":
        from . import studio
        print(studio.login())
    elif cmd == "post-on-approve" and args[1:2] in (["on"], ["off"]):
        store.set_setting(post_on_approve=args[1] == "on")
        print("Post right after approval:", args[1])
    elif cmd == "music" and args[1:2] in (["on"], ["off"]):
        store.set_setting(library_music=args[1] == "on")
        print("Royalty-free background music:", args[1])
    elif cmd == "upload" and args[1:2] == ["browser"]:
        from . import studio
        if not studio.signed_in():
            sys.exit("Not signed in yet. Run: crimson clips login")
        store.set_setting(upload="browser")
        print("Upload mode: browser (public right away).")
    elif cmd == "upload" and args[1:2] in (["api"], ["manual"]):
        store.set_setting(upload=args[1])
        print("Upload mode:", args[1], "" if args[1] == "manual" or youtube.ready() else "(connect YouTube first: crimson clips connect)")
    elif cmd == "connect":
        c = youtube.connect()
        store.set_setting(channel_url=c["url"])
        print(f"Connected to {c['title']} ({c['subs']:,} subscribers).")
    elif cmd == "streamers":
        _streamer([])
    elif cmd == "streamer":
        _streamer(args[1:])
    elif cmd == "tick":
        print(bot.tick())
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
