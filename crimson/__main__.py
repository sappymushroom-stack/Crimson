"""Run Crimson.

    python -m crimson chat     text chat in the terminal (Stage 1)
"""
import sys

from .brain import Brain, BrainError

RED, DIM, RESET = "\033[38;5;160m", "\033[2m", "\033[0m"


def chat():
    try:
        brain = Brain()
    except BrainError as e:
        sys.exit(f"Crimson can't start: {e}")
    print(f"{RED}CRIMSON{RESET} {DIM}online ({brain.backend.name}). Type to talk, Ctrl+C or 'exit' to quit.{RESET}")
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
        print(f"{RED}crimson ›{RESET} ", end="", flush=True)
        try:
            for chunk in brain.stream(text):
                print(chunk, end="", flush=True)
            print()
        except BrainError as e:
            print(f"\n{DIM}[{e}]{RESET}")


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else "chat"
    if cmd == "chat":
        chat()
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
