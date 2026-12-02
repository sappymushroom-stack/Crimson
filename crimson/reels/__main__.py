"""Reels bot from the terminal:  .venv/bin/python -m crimson.reels <command>   (or: crimson reels <command>)

  status         what it's doing, what's waiting, what posted
  sync           re-read your Instagram posts and stats now
  make           make one reel now (takes a few minutes)
  show           open the waiting reel in QuickTime
  approve        OK the waiting reel (posts at the next posting hour); add --now to post right away.
                 Without Instagram connected (manual mode) it goes to the Crimson Reels album in Photos.
  reject         turn it down and make another
  auto on|off    post on its own / ask first
  pause|resume   stop or restart the whole bot
  per-day N      posts a day
  tick           run the scheduler once
"""
import sys

from . import bot, insights, store


def main(args):
    cmd = args[0] if args else "status"
    if cmd == "status":
        print(bot.status())
    elif cmd == "sync":
        print(insights.sync())
    elif cmd == "make":
        item = bot.make_reel()
        print(f"Made '{item['title']}' ({item['seconds']}s): {item['file']}\n\nCaption:\n{item['caption']}\n\nWhy: {item['why']}")
    elif cmd == "show":
        item = bot.show()
        print(f"Opened '{item['title']}'.\n\n{item['caption']}" if item else "Nothing waiting.")
    elif cmd == "approve":
        now = "--now" in args
        if bot.manual():
            item = bot.approve(wait=True)
            print(f"'{item['title']}' is in the Crimson Reels album in Photos, caption included (and on the clipboard)."
                  if item else "Nothing waiting.")
            return
        item = bot.approve(now=False)
        if not item:
            sys.exit("Nothing waiting.")
        if now:
            print("Posting...")
            print("Posted:", bot.publish(item["id"]))
        else:
            print(f"Approved '{item['title']}'. It goes up at the next posting hour.")
    elif cmd == "reject":
        item = bot.reject(remake=False)
        print(f"Turned down '{item['title']}'." if item else "Nothing waiting.")
    elif cmd == "auto" and args[1:2] in (["on"], ["off"]):
        store.set_setting(auto=args[1] == "on")
        print("Auto posting is", args[1])
    elif cmd in ("pause", "resume"):
        store.set_setting(enabled=cmd == "resume")
        print("Reels bot", "paused" if cmd == "pause" else "running")
    elif cmd == "per-day" and args[1:2] and args[1].isdigit():
        store.set_setting(per_day=max(1, min(int(args[1]), 6)), hours=None)
        print("Posts a day:", store.settings()["per_day"])
    elif cmd == "tick":
        print(bot.tick())
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
