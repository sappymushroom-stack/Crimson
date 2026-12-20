"""Leads bot from the terminal:  crimson leads <command>

  status              what it's doing and what it needs
  check               test the mailbox sign-in (sends nothing)
  on | off            start or stop emailing people
  pause | resume      stop or restart the whole bot
  find ["City, ST"]   find businesses now (next area on the list, or this one)
  draft [N]           write emails for the businesses it found (sends nothing)
  drafts              read the emails that are waiting
  skip ID             don't email this one
  report              today's report and call list
  show ID             everything about one business, with the whole conversation
  called ID yes|no|later|stop     what happened when you phoned
  build ID website|ad             build it (or rebuild it) now
  open ID             look at what was built
  deliver ID          email the client what was built (look first)
  done ID             you've handled what it asked you for
  areas "City, ST" ...            where to look
  set offer|price "words"         what you sell and for how much
  set per_day|call_list N         how many emails (at most) and calls a day
"""
import json
import subprocess
import sys

from . import bot, finder, mail, store


def need(lead_id):
    x = store.get(lead_id)
    if not x:
        sys.exit("No business with that number.")
    return x


def main(args):
    cmd, rest = (args[0] if args else "status"), args[1:]
    if cmd == "status":
        print(bot.status())
    elif cmd == "check":
        print(mail.check())
    elif cmd == "on":
        if mail.missing():
            sys.exit(mail.check())
        print(mail.check())
        store.set_setting(sending=True, enabled=True, send_fails=0)
        print(f"Sending is on: up to {bot.cap()} new emails a day, weekdays. Stop any time: crimson leads off")
    elif cmd == "off":
        store.set_setting(sending=False)
    elif cmd in ("pause", "resume"):
        store.set_setting(enabled=cmd == "resume")
    elif cmd == "find":
        print("Found {1} new businesses in {0}.".format(*finder.find(rest[0] if rest else None)))
    elif cmd == "draft":
        print("Wrote", bot.write_drafts(int(rest[0]) if rest else None))
    elif cmd == "drafts":
        for x in store.leads():
            if x.get("draft"):
                print(f"\n#{x['id']} {x['name']} <{x['email']}>\nSubject: {x['draft']['subject']}\n\n{x['draft']['body']}\n{'-' * 60}")
    elif cmd == "report":
        print(bot.report())
    elif cmd == "areas" and rest:
        store.set_setting(areas=rest)
    elif cmd == "set" and len(rest) == 2 and rest[0] in ("offer", "price"):
        store.set_setting(**{rest[0]: rest[1]})
    elif cmd == "set" and len(rest) == 2 and rest[0] in ("per_day", "call_list") and rest[1].isdigit():
        store.set_setting(**{rest[0]: min(int(rest[1]), 50)})
    elif cmd == "called" and len(rest) == 2:
        print("Noted:", bot.called(rest[0], rest[1])["name"])
    elif cmd in ("skip", "show", "open", "deliver", "done", "build") and rest:
        x = need(rest[0])
        if cmd == "skip":
            store.update(x["id"], status="no", draft=None, note="Skipped by you.")
        elif cmd == "show":
            print(json.dumps(x, indent=1))
        elif cmd == "open":
            files = [store.SITES / x["id"] / "index.html", store.ADS / x["id"] / "ad.mp4", store.ADS / x["id"] / "plan.json"]
            for f in [f for f in files if f.exists()] or sys.exit("Nothing built yet."):
                subprocess.run(["open", str(f)])
        elif cmd == "deliver":
            bot.deliver(x["id"])
            print("It goes out within a few minutes." if store.settings()["sending"] else "It's ready, but sending is off.")
        elif cmd == "done":
            store.update(x["id"], needs_him="")
        elif rest[1:2] in (["website"], ["ad"]):
            from . import maker
            made = maker.website(x) if rest[1] == "website" else maker.video(x)
            store.update(x["id"], job={**(x.get("job") or {}), rest[1]: "ready" if made else "prompt"})
            print(made or f"No Higgsfield key yet. The prompt is in {store.ADS / x['id'] / 'plan.json'}")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
