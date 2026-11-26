"""Time and date. Added to every message as context, so Crimson always knows the time without a tool call."""
import time


def context():
    t = time.localtime()
    return f"(Right now it is {time.strftime('%A %-d %B %Y, %-I:%M %p', t)} local time.)"
