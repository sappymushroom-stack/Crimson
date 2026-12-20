"""Ad maker: plans and makes short vertical video ads. Its own part of Crimson, separate from the leads bot.

  maker.py     Claude plans the ad, Higgsfield makes the video (about $3 each, paid by him)
  __main__.py  crimson ads ...

It is OFF until he runs `crimson ads on` (needs HIGGSFIELD_KEY in .env). While it's off nothing is spent, the leads bot
doesn't offer ads, and owners who ask about them are only noted down.

Other parts use just these: is_on(), price(), plan(name, facts), video(name, facts), file(name).
`name` is any short id (the leads bot uses the business's number); `facts` is text about the business.
Files are in data/ads/<name>/ (gitignored): plan.json, job.json, ad.mp4.
"""
import json
import os

from crimson import config

DATA = config.DATA_DIR / "ads"
SETTINGS = DATA / "settings.json"
DEFAULTS = {
    "on": False,
    "price_usd": 50,        # what clients pay per ad, "starting at"
    "max_cost_usd": 5.0,    # never spend more than this making one video
    "seconds": 15,
}


def settings():
    try:
        return {**DEFAULTS, **json.loads(SETTINGS.read_text(encoding="utf-8"))}
    except FileNotFoundError:
        return dict(DEFAULTS)


def set_setting(**changes):
    saved = {**settings(), **changes}
    DATA.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS.with_suffix(".tmp")
    tmp.write_text(json.dumps(saved, indent=1), encoding="utf-8")
    os.replace(tmp, SETTINGS)


def is_on():
    return bool(settings()["on"]) and config.has("HIGGSFIELD_KEY")


def price():
    return f"video ads start at ${settings()['price_usd']:g} each"


def file(name):
    return DATA / str(name) / "ad.mp4"


def plan(name, facts):
    from . import maker
    return maker.plan(name, facts)


def video(name, facts):
    from . import maker
    return maker.video(name, facts)
