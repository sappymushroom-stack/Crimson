# Crimson

A voice-first, Jarvis-style assistant that runs on this Mac.

**Status:** Stages 1 to 4 of 5 are working: a web dashboard (plus terminal modes) where you talk or type to Crimson and it answers out loud.

## Run it

Open a new Terminal window and type:

```bash
crimson
```

That starts Crimson and opens its dashboard in its own Chrome window (http://localhost:7777).

| Command | What it does |
|---|---|
| `crimson` | Start the dashboard and open its window |
| `crimson stop` / `crimson restart` | Stop or restart the dashboard server |
| `crimson talk` | Hands-free in the terminal (say "goodbye" to stop) |
| `crimson chat` | Type in the terminal; add `--quiet` for text only |
| `crimson voices` | Pick a voice style and voice for the terminal modes |
| `crimson say "text"` | Speak one line (voice test) |

## The dashboard

- **Hold to talk:** hold the round button, or hold the **Space bar**, while you speak, then let go.
- **Hands-free:** tick it, and Crimson listens all the time. It replies when you pause, and ignores the mic while it's talking.
- **Type** in the box as a fallback. Press **Esc** or **Stop** to cut Crimson off mid-sentence.
- **⚙ Voice:** choose the style (Butler: calm British; Hype: high-energy American), the voice, and the speed.
  In Chrome, Butler defaults to **Google UK English Male**, the voice the old Crimson used.
- The ring shows what Crimson is doing: standing by, listening, recording, transcribing, thinking, or speaking.

## Setup (first time, or on a new Mac)

```bash
~/Crimson/scripts/setup.sh
```

It creates the Python 3.12 environment, installs the packages, creates `.env` from `.env.example`, and adds the
`crimson` command to `~/.zshrc`. Put your own values in `.env`, and never paste keys into a chat.

By default Crimson thinks with your Claude subscription through Claude Code. Check that it's signed in
with `claude auth status`; if it isn't, run `claude auth login`.

## Microphone permission (one time)

- **Dashboard:** the first time you hold to talk, Chrome asks to use the microphone. Click **Allow**.
  If you blocked it by mistake, click the mic icon in the address bar and choose Allow.
- **Terminal modes (`crimson talk`):** macOS asks whether Terminal may use the microphone. Click **Allow**.
- If either one never hears you, open **System Settings → Privacy & Security → Microphone**, switch on
  **Google Chrome** (dashboard) or **Terminal** (terminal modes), then quit that app (Cmd+Q) and reopen it.

## Settings (`.env`, all optional)

- `CRIMSON_BRAIN`: `claude-code` (the default, your subscription) or `api` (needs `ANTHROPIC_API_KEY`).
- `CRIMSON_CHAT_MODEL`: `haiku` (the default, fastest), `sonnet`, or `opus`.
- `WHISPER_MODEL`: `tiny.en` (fastest), `base.en` (the default), or `small.en` (more accurate, slower).
- `LISTEN_PAUSE` (terminal): seconds of silence that end your turn. The default is 0.9.
- `LISTEN_SENSITIVITY` (terminal): how much louder than the room you need to be. The default is 3.0; lower it if Crimson misses you.
- `PORT`: the dashboard port. The default is 7777.

## Common problems

- **"You have not agreed to the Xcode license agreements"**: run `sudo xcodebuild -license accept` in Terminal.
- **"Claude Code isn't signed in"**: run `claude auth login`.
- **The dashboard says OFFLINE**: the server stopped. Run `crimson restart` and check `logs/server.log`.
- **Crimson doesn't hear you**: check the microphone permissions above.
- **No voice in the dashboard**: open ⚙ Voice and make sure it isn't set to "Voice replies: off". Then click Test Voice.
- **`crimson: command not found`**: open a new Terminal window, or run `source ~/.zshrc`.
- **Brain errors**: details are in `logs/claude-code.log`.
