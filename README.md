# Crimson

A voice-first, Jarvis-style assistant that runs on this Mac.

**Status:** Stages 1 to 3 of 5 are working: talk to Crimson out loud, hands-free, and it answers out loud.

## Run it

```bash
cd ~/Crimson
.venv/bin/python -m crimson talk            # hands-free: just talk (say "goodbye" to stop)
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

## Microphone permission (one time)

The first time you run `crimson talk` from Terminal, macOS asks whether Terminal may use the microphone. Click **Allow**.
If you clicked "Don't Allow", or Crimson never hears you:

1. Open **System Settings** → **Privacy & Security** → **Microphone**.
2. Turn on the switch next to **Terminal** (or iTerm, or whichever app you run Crimson from).
3. Quit that app completely (Cmd+Q), open it again, and rerun `crimson talk`.

## Listening settings (in `.env`, all optional)

- `WHISPER_MODEL`: `tiny.en` (fastest), `base.en` (the default), `small.en` (more accurate, slower).
- `LISTEN_PAUSE`: seconds of silence that end your turn. The default is 0.9.
- `LISTEN_SENSITIVITY`: how much louder than the room you need to be. The default is 3.0; lower it if Crimson misses you, raise it if noise sets it off.

## Common problems

- **"You have not agreed to the Xcode license agreements"**: run `sudo xcodebuild -license accept` in Terminal.
- **"Claude Code isn't signed in"**: run `claude auth login`.
- **Crimson doesn't hear you**: check the microphone permission above. Then try `LISTEN_SENSITIVITY=2` in `.env`.
- **Brain errors**: details are written to `logs/claude-code.log`.
