"""Voice styles and the voice picker, like the old Crimson's Style and Voice menus.

A style sets how Crimson talks (its manner) and which voice it uses by default.
Your choice is saved in data/settings.json, so it sticks between runs.

    python -m crimson voices      (or type /voice inside the chat)
"""
import json
import re
import subprocess
from functools import lru_cache

from . import config

SETTINGS_FILE = config.DATA_DIR / "settings.json"

# Same two styles as the old build. Each lists Mac voices to try, best first.
STYLES = {
    "butler": {
        "label": "Butler (calm British male)",
        "voices": ["Daniel (English (UK))", "Daniel", "Reed (English (UK))", "Eddy (English (UK))"],
        "rate": 185,
        "greet": "Voice calibrated. Ready when you are.",
        "manner": "a composed, precise British AI butler: polished, calm, quietly confident, "
                  "with a light touch of dry wit. Never say sir, madam or any title; just talk to them directly.",
    },
    "hype": {
        "label": "Hype (high-energy American male)",
        "voices": ["Reed (English (US))", "Eddy (English (US))", "Rocko (English (US))", "Ralph", "Fred"],
        "rate": 200,
        "greet": "Crimson is locked in and ready. Let's go!",
        "manner": "a loud, confident, high-energy American hype coach: punchy short sentences, big motivating "
                  "energy, upbeat and direct, like a pumped-up pro wrestling champion talking to a teammate before "
                  "a match, but still precise about the facts. Do not quote or imitate any real person or their "
                  "catchphrases.",
    },
}
DEFAULT_STYLE = "butler"

# Novelty and female voices are left out of the menu, as they were in the old build.
SKIP = re.compile(r"^(Albert|Bad News|Bahh|Bells|Boing|Bubbles|Cellos|Wobble|Good News|Jester|Organ|Superstar|"
                  r"Trinoids|Whisper|Zarvox|Grandma|Flo|Sandy|Shelley|Karen|Kathy|Moira|Samantha|Tessa|Tara|"
                  r"Victoria|Allison|Ava|Susan|Serena|Kate|Fiona|Veena|Zoe|Nicky|Joelle)\b", re.I)


# ----------------------------------------------------------------- saved settings
def load():
    try:
        return json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(**changes):
    s = load()
    s.update(changes)
    SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_FILE.write_text(json.dumps(s, indent=2), encoding="utf-8")


def current_style():
    name = load().get("style", DEFAULT_STYLE)
    return name if name in STYLES else DEFAULT_STYLE


@lru_cache(maxsize=1)
def installed_voices():
    """English male voices on this Mac, as (name, accent) pairs."""
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True).stdout
    voices, seen = [], set()
    for line in out.splitlines():
        m = re.match(r"^(.+?)\s+(en_[A-Z]{2})\s+#", line)
        if m and not SKIP.match(m.group(1)) and m.group(1) not in seen:
            seen.add(m.group(1))
            voices.append((m.group(1), m.group(2)))
    return voices


def current_voice():
    """(voice, rate): the saved pick, else .env's SAY_VOICE, else the style's best installed voice."""
    s, style = load(), STYLES[current_style()]
    rate = str(s.get("rate") or config.get("SAY_RATE") or style["rate"])
    if s.get("voice"):
        return s["voice"], rate
    if config.get("SAY_VOICE"):
        return config.get("SAY_VOICE"), rate
    names = {n for n, _ in installed_voices()}
    return next((v for v in style["voices"] if v in names), "Daniel"), rate


def manner():
    return STYLES[current_style()]["manner"]


def preview(voice, rate, text):
    subprocess.run(["say", "-v", voice, "-r", str(rate), text])


# ----------------------------------------------------------------- the menu
def pick():
    """Interactive picker. Returns True if anything changed."""
    changed = False
    while True:
        style = current_style()
        voice, rate = current_voice()
        print(f"\nStyle: {STYLES[style]['label']}   Voice: {voice}   Speed: {rate}")
        print("  s) change style    v) change voice    r) change speed    t) test    Enter) done")
        choice = input("voice › ").strip().lower()
        if not choice:
            return changed
        if choice == "t":
            preview(voice, rate, STYLES[style]["greet"])
        elif choice == "s":
            keys = list(STYLES)
            for i, k in enumerate(keys, 1):
                print(f"  {i}) {STYLES[k]['label']}")
            n = input("style number › ").strip()
            if n.isdigit() and 1 <= int(n) <= len(keys):
                save(style=keys[int(n) - 1], voice=None, rate=None)   # new style brings its own voice
                changed = True
                v, r = current_voice()
                preview(v, r, STYLES[keys[int(n) - 1]]["greet"])
        elif choice == "v":
            voices = installed_voices()
            recommended = STYLES[style]["voices"]
            voices.sort(key=lambda x: (x[0] not in recommended, x[1], x[0]))
            for i, (name, accent) in enumerate(voices, 1):
                star = "  (recommended)" if name in recommended else ""
                print(f"  {i:2}) {name}  [{accent.replace('en_', '')}]{star}")
            print("Type a number to hear it. Type 'keep' to use the last one you heard. Enter to go back.")
            heard = None
            while True:
                n = input("voice number › ").strip().lower()
                if not n:
                    break
                if n == "keep" and heard:
                    save(voice=heard)
                    changed = True
                    print(f"Using {heard}.")
                    break
                if n.isdigit() and 1 <= int(n) <= len(voices):
                    heard = voices[int(n) - 1][0]
                    preview(heard, rate, f"This is {heard.split(' (')[0]}. Crimson online, all systems nominal.")
        elif choice == "r":
            n = input("speed in words per minute (150 slow, 190 normal, 230 fast) › ").strip()
            if n.isdigit() and 100 <= int(n) <= 350:
                save(rate=int(n))
                changed = True
                v, r = current_voice()
                preview(v, r, "How's this pace?")
