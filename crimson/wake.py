"""Wake word: in hands-free mode, Crimson only answers when you say its name.

Works on the transcript (Whisper already runs locally), so no extra model or account is needed.
  "Crimson, what's the weather?"   answers straight away
  "Crimson."  ...  "what's the weather?"   answers the next thing you say within WAKE_WINDOW seconds
Anything said without the name is ignored and not shown or saved.

If this ever uses too much CPU, a dedicated detector (e.g. Picovoice Porcupine with a custom
"Crimson" keyword) can replace check() without changing anything else.
"""
import re
import time

from . import config

# "Crimson" plus the ways Whisper tends to mishear it
NAME = re.compile(r"\b(hey[\s,]+)?(crimson|krimson|crimsen|crimsin|crimpson|crimzon)\b[\s,.!?:;-]*", re.I)
WINDOW = float(config.get("WAKE_WINDOW", "8"))


class Wake:
    def __init__(self):
        self.armed_until = 0.0

    def check(self, text):
        """Return (woken, request). request is what to answer ('' means just the name was said)."""
        if time.time() < self.armed_until:      # name was said a moment ago: this is the request
            self.armed_until = 0.0
            return True, NAME.sub("", text, count=1).strip()
        m = NAME.search(text)
        if not m:
            return False, ""
        request = re.sub(r"\s+", " ", text[:m.start()] + " " + text[m.end():]).strip(" ,.!?")
        if not request:
            self.armed_until = time.time() + WINDOW
        return True, request
