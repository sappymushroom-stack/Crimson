"""Run Crimson.

    python -m crimson chat            type to Crimson; it answers out loud
    python -m crimson chat --quiet    same, text only
    python -m crimson say "text"      speak a line (voice test)
"""
import sys

from .brain import Brain, BrainError

RED, DIM, RESET = "\033[38;5;160m", "\033[2m", "\033[0m"


def make_voice(quiet):
    if quiet:
        return None
    from .tts import Voice
    return Voice()


def chat(quiet=False):
    try:
        brain = Brain()
    except BrainError as e:
        sys.exit(f"Crimson can't start: {e}")
    voice = make_voice(quiet)
    mode = "text only" if voice is None else f"voice: {voice.engine.name}"
    print(f"{RED}CRIMSON{RESET} {DIM}online ({brain.backend.name}, {mode}). Type to talk, Ctrl+C or 'exit' to quit.{RESET}")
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
            from . import voices
            if voices.pick():
                brain.backend.reset()   # a new style changes how Crimson talks
            continue
        print(f"{RED}crimson ›{RESET} ", end="", flush=True)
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
        except KeyboardInterrupt:   # Ctrl+C while it's talking: stop talking, keep the chat open
            if voice:
                voice.stop()
            print()
            continue
        if voice:
            for err in voice.flush():
                print(f"{DIM}[voice] {err}{RESET}")


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "chat"
    if cmd == "chat":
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
