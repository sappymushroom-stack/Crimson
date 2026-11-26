# Crimson: project context

A personal, voice-first, Jarvis-style assistant on a MacBook (Apple Silicon). The owner edits and runs this code themselves, so keep it simple, readable, and modular.

## Layout
- `crimson/` is the Python package. Run it with `.venv/bin/python -m crimson <cmd>`.
  - `config.py` reads `.env`. Real environment variables take priority.
  - `brain.py` holds the swappable backends `claude-code` (the default: the Claude subscription through a warm `claude -p` stream-json process) and `api` (the Anthropic SDK, `claude-opus-5-5`). It keeps the conversation history.
  - `personality.md` is the system prompt. Replies are spoken, so they are short and contain no markdown.
- `.env` holds the real keys. It is gitignored. Never print it, and never ask the user to paste keys into chat.
- The venv is `.venv/` (Python 3.12 from uv, not system Python).

## Not part of this repo (gitignored, but live: don't move or break them)
- `projects/lebron-auto-reply/` is an auto-reply bot that runs in the background, with a kill switch app.
- `hands/CrimsonHands.app` is the old screen-control helper and its kill switch.
- `browser-profile/` and `data/agents.json` belong to the old build.
- `_old/` holds the previous single-file build (server.py and index.html on port 7777), kept for reference.

## Mac quirks
- The Xcode license may not be accepted, which blocks `/usr/bin/git` and `/usr/bin/python3`. Until it is, use `/Library/Developer/CommandLineTools/usr/bin/git`.
- There is no Homebrew yet.

## Build stages
1. Terminal text chat: done.
2. Fish Audio TTS with the user's Jarvis voice.
3. STT with faster-whisper.
4. Web dashboard HUD.
5. Extras: wake word, memory, and tools.
