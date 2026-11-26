# Crimson

A voice-first, Jarvis-style assistant that runs on this Mac.

**Status:** Stages 1 and 2 of 5 are working: chat with Claude in the terminal, with replies spoken out loud.

## Run it

```bash
cd ~/Crimson
.venv/bin/python -m crimson chat            # type, and it answers out loud
.venv/bin/python -m crimson chat --quiet    # text only
.venv/bin/python -m crimson say "Testing"   # voice check
```

Press Ctrl+C while it's talking to stop the speech.

**Pick a voice:** run `.venv/bin/python -m crimson voices`, or type `/voice` in the chat. Choose a style
(Butler: calm British; Hype: high-energy American), then hear any voice by number and type `keep` to use it.
More voices: System Settings → Accessibility → Spoken Content → System Voice → Manage Voices.

## Setup (first time)

1. Install Python 3.12 with uv (already done on this Mac):
   `uv venv --python 3.12 .venv && uv pip install --python .venv/bin/python -r requirements.txt`
2. Copy `.env.example` to `.env` and put your own values in it. Never paste keys into a chat.
3. By default Crimson thinks with your Claude subscription through Claude Code. Check that it's signed in
   with `claude auth status`; if it isn't, run `claude auth login`.

## Common problems

- **"You have not agreed to the Xcode license agreements"**: run `sudo xcodebuild -license accept` in Terminal.
- **"Claude Code isn't signed in"**: run `claude auth login`.
- **Brain errors**: details are written to `logs/claude-code.log`.
