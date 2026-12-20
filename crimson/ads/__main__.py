"""Ad maker from the terminal:  crimson ads <command>

  status        on or off, the price, and who has asked about ads
  on | off      start or stop offering and making ads (on needs HIGGSFIELD_KEY in .env)
  price N       what one ad starts at, in dollars
  plan ID       write the idea and video prompt for a business from the leads bot (no Higgsfield, no cost)
  make ID       make the video (about $3 of Higgsfield credit)
  open ID       look at it
"""
import json
import subprocess
import sys

from crimson import ads, config
from crimson.leads import finder, store


def main(args):
    cmd, rest = (args[0] if args else "status"), args[1:]
    if cmd == "status":
        print(f"Ad maker is {'on' if ads.is_on() else 'off'}. {ads.price()[0].upper() + ads.price()[1:]}.")
        if not config.has("HIGGSFIELD_KEY"):
            print("Needs HIGGSFIELD_KEY in .env before it can be turned on.")
        for x in store.leads():
            if x.get("asked_ads"):
                print(f"Asked about ads: #{x['id']} {x['name']}, {x['area']} {store.show_phone(x['phone'])}")
    elif cmd == "on":
        if not config.has("HIGGSFIELD_KEY"):
            sys.exit("Add HIGGSFIELD_KEY to .env first (KEY_ID:SECRET from console.higgsfield.ai).")
        ads.set_setting(on=True)
        print("Ads are on. The leads bot offers them from now on.")
    elif cmd == "off":
        ads.set_setting(on=False)
        print("Ads are off.")
    elif cmd == "price" and rest and rest[0].lstrip("$").isdigit():
        ads.set_setting(price_usd=int(rest[0].lstrip("$")))
        print(ads.price())
    elif cmd in ("plan", "make", "open") and rest:
        x = store.get(rest[0]) or sys.exit("No business with that number.")
        if cmd == "plan":
            print(json.dumps(ads.plan(x["id"], finder.facts(x)), indent=1))
        elif cmd == "make":
            if not ads.is_on():
                sys.exit("Ads are off. Turn them on first: crimson ads on")
            print(ads.video(x["id"], finder.facts(x)))
        else:
            made = [f for f in (ads.file(x["id"]), ads.DATA / x["id"] / "plan.json") if f.exists()]
            subprocess.run(["open", str(made[0])]) if made else sys.exit("Nothing made yet.")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
