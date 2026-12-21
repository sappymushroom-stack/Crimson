"""Car deal finder from the terminal:  crimson cars <command>

  login               open the car finder's Chrome to sign in to Facebook (once)
  new                 answer the questions: what car, budget, years, miles, where, must-haves, deal-breakers
  wants               what it's looking for now
  set KEY "value"     change one answer, e.g. set max_price 15k, set queries "tacoma, 4runner"
  search              search Marketplace now, rate the listings, open the report (takes a few minutes)
  status              the top rated cars from the last search
  report              open the last report again
  watch on|off        re-search every few hours and tell you about new good deals
  set per_search N    how many listings to open and rate per search (default 25)
"""
import sys

from . import bot, market, store, wants


def main(args):
    cmd, rest = (args[0] if args else "status"), args[1:]
    if cmd == "login":
        print(market.login())
    elif cmd == "new":
        wants.ask_in_terminal()
        if input("\nSearch now? [Y/n] ").strip().lower() in ("", "y", "yes"):
            cmd = "search"
    elif cmd == "wants":
        print(wants.describe(store.wants()))
    elif cmd == "set" and len(rest) == 2 and rest[0] in ("per_search", "watch_hours", "alert_at") and rest[1].isdigit():
        store.set_setting(**{rest[0]: max(1, min(int(rest[1]), 60))})
    elif cmd == "set" and len(rest) == 2:
        print(wants.describe(wants.save({rest[0]: rest[1]})))
    elif cmd == "status":
        print(bot.status())
    elif cmd == "report":
        bot.open_report() or print("No searches yet.")
    elif cmd == "watch" and rest and rest[0] in ("on", "off"):
        store.set_setting(watch=rest[0] == "on")
        print(f"Watch mode {rest[0]}.")
    elif cmd != "search":
        print(__doc__)
    if cmd == "search":
        print("Searching Marketplace (a few minutes; the Chrome window does the reading)...")
        try:
            folder, results, total = bot.search()
        except (ValueError, PermissionError) as e:
            sys.exit(str(e))
        print(f"Found {total} listings, rated {len(results)}. {bot.best_line(results)}\nReport: {folder / 'report.html'}")


if __name__ == "__main__":
    main(sys.argv[1:])
