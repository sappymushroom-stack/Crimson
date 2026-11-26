"""Run Crimson.

    python -m crimson serve           the web dashboard at http://localhost:7777
    python -m crimson talk            hands-free in the terminal: talk out loud, it answers out loud
    python -m crimson talk --wake     same, but only answers when you say "Crimson"
    python -m crimson chat            type to Crimson; it answers out loud
    python -m crimson chat --quiet    same, text only
    python -m crimson voices          pick a voice style and voice
    python -m crimson say "text"      speak a line (voice test)
"""
import re
import sys

from .brain import Brain, BrainError

RED, DIM, RESET = "\033[38;5;160m", "\033[2m", "\033[0m"
# Said out loud to end talk mode
GOODBYE = re.compile(r"\b(goodbye|good night|stop listening|go to sleep|shut down)\b", re.I)


def start_brain():
    try:
        return Brain()
    except BrainError as e:
        sys.exit(f"Crimson can't start: {e}")


def make_voice(quiet):
    if quiet:
        return None
    from .tts import Voice
    return Voice()


def reply(brain, voice, text):
    """Stream Crimson's answer to the screen and the speaker. Ctrl+C cuts it off."""
    print(f"{RED}crimson ›{RESET} ", end="", flush=True)
    try:
        try:
            for chunk in brain.stream(text):
                print(chunk, end="", flush=True)
                if voice:
                    voice.feed(chunk)
            print()
        except BrainError as e:
            print(f"\n{DIM}[{e}]{RESET}")
            if voice:
                voice.feed(e.spoken)
        if voice:
            for err in voice.flush():
                print(f"{DIM}[voice] {err}{RESET}")
    except KeyboardInterrupt:   # stop talking, keep Crimson open
        if voice:
            voice.stop()
        print()


def handle_voice_command(brain):
    from . import voices
    if voices.pick():
        brain.backend.reset()   # a new style changes how Crimson talks


def chat(quiet=False):
    brain = start_brain()
    voice = make_voice(quiet)
    mode = "text only" if voice is None else f"voice: {voice.engine.name}"
    print(f"{RED}CRIMSON{RESET} {DIM}online ({brain.backend.name}, {mode}). "
          f"Type to talk, /voice to change voice, Ctrl+C or 'exit' to quit.{RESET}")
    while True:
        try:
            text = input("\nyou › ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if not text:
            continue
        if text.lower() in ("exit", "quit", "bye"):
            break
        if text.lower() in ("/voice", "/voices"):
            handle_voice_command(brain)
            continue
        reply(brain, voice, text)


def talk(wake=False):
    """Hands-free loop: listen, think, speak. The mic is off while Crimson talks, so it never hears itself."""
    from .stt import Listener
    print(f"{DIM}Loading speech recognition...{RESET}", flush=True)
    listener = Listener()
    waker = None
    if wake:
        from .wake import Wake
        waker = Wake()
    brain = start_brain()
    voice = make_voice(False)
    print(f"{RED}CRIMSON{RESET} {DIM}listening ({brain.backend.name}, ears: {listener.engine.name} "
          f"{listener.engine.model_name}, voice: {voice.engine.name}). "
          f"{'Say Crimson to wake me. ' if waker else 'Just talk. '}Say 'goodbye' or press Ctrl+C to stop.{RESET}")
    voice.say("Online and listening.")
    while True:
        try:
            print(f"\n{DIM}● listening...{RESET}", end="\r", flush=True)
            text = listener.listen(on_start=lambda: print(f"{DIM}● hearing you... {RESET}", end="\r", flush=True))
        except KeyboardInterrupt:
            print()
            break
        if not text:
            continue
        if waker:
            woken, text = waker.check(text)
            if not woken:
                continue
            if not text:
                voice.say("Yes?")
                continue
        print(f"you › {text}          ")
        if GOODBYE.search(text):
            voice.say("Signing off.")
            break
        reply(brain, voice, text)


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "talk"
    if cmd == "serve":
        from .server import serve
        serve()
    elif cmd == "talk":
        talk(wake="--wake" in args)
    elif cmd == "chat":
        chat(quiet="--quiet" in args)
    elif cmd == "voices":
        from . import voices
        voices.pick()
    elif cmd == "say":
        from .tts import Voice
        for err in Voice().say(" ".join(args[1:]) or "Crimson online. All systems nominal."):
            print(f"[voice] {err}")
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
