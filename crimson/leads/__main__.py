"""Leads bot from the terminal:  crimson leads <command>

  status              what it's doing and what it needs
  setup               connect your mailbox: asks a few questions, signs in, sends you a test
  test YOU@EMAIL      send yourself one of the waiting emails
  check               test the mailbox sign-in (sends nothing)
  on | off            start or stop emailing people
  pause | resume      stop or restart the whole bot
  find ["City, ST"]   find businesses now (next area on the list, or this one)
  draft [N]           write emails for the businesses it found (sends nothing)
  drafts              read the emails that are waiting
  skip ID             don't email this one
  report              today's report and call list
  page                the outreach page: call, message and log each business with buttons
  show ID             everything about one business, with the whole conversation
  called ID yes|no|later|stop ["what they said"]     what happened when you phoned; the website uses what they said
  email ID THEIR@EMAIL            save the address they gave you
  build ID            build the website now (or make the changes that are waiting)
  change ID "words"   change the site, e.g. what the owner told you on the phone ("hours are Mon-Fri 8-5")
  photo ID FILE...    add the owner's photos to the site (then: change ID "use the new photos")
  undo ID             go back to the version before the last change
  open ID             look at the site in your browser
  deliver ID          email the client pictures of the site (look first)
  preview ID          put the draft online, hidden from Google: a link you can text them (then again after changes)
  publish ID [--anyway]           put the site online (Netlify); again after changes to update it
  unpublish ID        take it offline
  domain ID name.com  use the client's own domain; prints what to set at their domain company
  netlify             check the Netlify sign-in
  done ID             you've handled what it asked you for
  areas "City, ST" ...            where to look
  set offer|price "words"         what you sell and for how much (video ads: crimson ads)
  set meeting_hours 14-20         when you can take video meetings on weekdays (your time)
  set weekend_hours 10-17         the same for Saturday and Sunday (0-0 for none)
  set build_ahead|auto_deliver on|off      build a free preview for everyone before contacting them; email it after a yes
  rewrite             write the waiting first emails and today's call lines again
  previews [N]        build the waiting preview sites now, instead of a few every 5 minutes
  set per_day|call_list N         how many emails (at most) and calls a day
"""
import json
import re
import subprocess
import sys

from crimson import config

from . import bot, finder, mail, maker, publish, setup, store


def need(lead_id):
    x = store.get(lead_id)
    if not x:
        sys.exit("No business with that number.")
    return x


def main(args):
    cmd, rest = (args[0] if args else "status"), args[1:]
    if cmd == "status":
        print(bot.status())
    elif cmd == "setup":
        setup.run()
    elif cmd == "test" and rest:
        setup.test(rest[0])
    elif cmd == "check":
        print(mail.check())
    elif cmd == "on":
        if mail.missing():
            sys.exit(mail.check())
        print(mail.check())
        store.set_setting(sending=True, enabled=True, send_fails=0, send_from="")
        print(f"Sending is on: up to {bot.cap()} new emails a day, weekdays. Stop any time: crimson leads off")
    elif cmd == "off":
        store.set_setting(sending=False, send_from="")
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
    elif cmd == "netlify":
        print(publish.check())
    elif cmd == "page":
        subprocess.run(["open", f"http://localhost:{config.get('PORT', '7777')}/outreach"])
    elif cmd == "report":
        print(bot.report())
    elif cmd == "areas" and rest:
        store.set_setting(areas=rest)
    elif cmd == "set" and len(rest) == 2 and rest[0] in ("offer", "price"):
        store.set_setting(**{rest[0]: rest[1]})
    elif cmd == "set" and len(rest) == 2 and rest[0] in ("per_day", "call_list") and rest[1].isdigit():
        store.set_setting(**{rest[0]: min(int(rest[1]), 50)})
    elif cmd == "set" and len(rest) == 2 and rest[0] in ("build_ahead", "auto_deliver") and rest[1] in ("on", "off"):
        store.set_setting(**{rest[0]: rest[1] == "on"})
    elif cmd == "set" and len(rest) == 2 and rest[0] in ("meeting_hours", "weekend_hours") and re.fullmatch(r"\d{1,2}-\d{1,2}", rest[1]):
        a, b = map(int, rest[1].split("-"))
        if not (0 <= a < b <= 24 or (a == b == 0 and rest[0] == "weekend_hours")):
            sys.exit("Use 24-hour times, like 14-20.")
        store.set_setting(**{rest[0]: [a, b]})
    elif cmd == "previews":
        with store.only_one("tick") as mine:   # so the server doesn't build the same one
            print("Built", bot.build_some(int(rest[0]) if rest else 3)) if mine else print("The bot is busy; it's probably building them. Try again in a few minutes.")
    elif cmd == "rewrite":
        print("Rewrote", bot.rewrite())
    elif cmd == "called" and len(rest) >= 2:
        print("Noted:", bot.called(rest[0], rest[1], " ".join(rest[2:]))["name"])
        if rest[1] == "yes":
            print("The bot builds their website within a few minutes and tells you.")
    elif cmd == "email" and len(rest) == 2:
        print("Saved for", bot.set_email(rest[0], rest[1])["name"])
    elif cmd in ("skip", "show", "open", "deliver", "done", "build", "change", "photo", "undo", "preview", "publish", "unpublish",
                 "domain") and rest:
        x = need(rest[0])
        if cmd == "skip":
            store.update(x["id"], status="no", draft=None, note="Skipped by you.")
        elif cmd == "show":
            print(json.dumps(x, indent=1))
        elif cmd == "open":
            page = store.SITES / x["id"] / "index.html"
            subprocess.run(["open", str(page)]) if page.exists() else sys.exit("Nothing built yet.")
        elif cmd == "deliver":
            bot.deliver(x["id"])
            print("It goes out within a few minutes." if store.settings()["sending"] else "It's ready, but sending is off.")
        elif cmd == "done":
            store.update(x["id"], needs_him="")
        elif cmd == "change" and rest[1:]:
            req = bot._change_request(x, " ".join(rest[1:]), by="him")
            req.pop("job", None)   # made right here, not by the bot as well
            store.update(x["id"], **req)
            print(maker.revise(store.get(x["id"])))
            store.update(x["id"], job={**(x.get("job") or {}), "website": "ready"})
            print("Look with: crimson leads open", x["id"], "  (undo:", f"crimson leads undo {x['id']})")
        elif cmd == "photo" and rest[1:]:
            print("Added:", ", ".join(maker.add_photo(x, f) for f in rest[1:]))
        elif cmd == "undo":
            print(maker.undo(x))
        elif cmd == "preview":
            print("Text them this link:", publish.publish(x["id"], preview=True))
        elif cmd == "publish":
            print("Live at", publish.publish(x["id"], anyway="--anyway" in rest))
        elif cmd == "unpublish":
            publish.unpublish(x["id"])
            print("It's offline.")
        elif cmd == "domain" and rest[1:]:
            print(publish.domain(x["id"], rest[1]))
        elif cmd == "build":
            y = store.get(x["id"])
            waiting = any(not c.get("done") for c in y.get("changes") or [])
            print(maker.revise(y) if waiting else maker.website(y))
            store.update(x["id"], job={**(y.get("job") or {}), "website": "ready"})
        else:
            print(__doc__)
    else:
        print(__doc__)


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except RuntimeError as e:   # plain words, not a page of code
        sys.exit(str(e))
