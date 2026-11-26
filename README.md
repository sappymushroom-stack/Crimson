# Crimson

A voice-first, Jarvis-style assistant that runs on this Mac.

**Status:** The original Crimson Command is restored as the main app, plus a change-voice button, memory between sessions, and weather and notes. Terminal modes (`crimson talk` and `crimson chat`) are extras.

## Run it

**Easiest:** click **Crimson** in the Dock. It's also in Launchpad, in the Applications folder, on your Desktop, and in
Spotlight (Cmd+Space, type "Crimson"). It starts Crimson and opens its window.

Or open a new Terminal window and type:

```bash
crimson
```

That starts Crimson and opens its dashboard in its own Chrome window (http://localhost:7777).

| Command | What it does |
|---|---|
| `crimson` | Start the dashboard and open its window |
| `crimson stop` / `crimson restart` | Stop or restart the dashboard server |
| `crimson talk` | Hands-free in the terminal (say "goodbye" to stop) |
| `crimson talk --wake` | Same, but only answers when you say "Crimson" |
| `crimson chat` | Type in the terminal; add `--quiet` for text only |
| `crimson voices` | Pick a voice style and voice for the terminal modes |
| `crimson say "text"` | Speak one line (voice test) |

## Crimson Command (the main app)

This is the original Crimson, restored exactly: the agent roster, the glowing core, briefings, builds, the same personality,
and everything it could do:

- **Hands-free:** the mic stays on while Crimson is open. Say **"Crimson"** and then your request, e.g. "Crimson, what is
  FORGE doing?" After Crimson asks you something, just answer. "Crimson, go to sleep" stands it down.
- **Voices:** click **▶ Change voice** under the core to hear the next voice. There are over 25 to cycle through. Or pick
  one from the menu. The **Style** menu switches between Hype and Butler.
- **Messages:** "Text Mom I'm on my way." Crimson opens Messages with the text typed in, reads it back, and only sends it
  when you say yes. WhatsApp, Slack and Discord work through screen control, the same way.
- **Auto-reply:** "Turn on auto-reply for LeBron" or "Stop auto-reply." **Control+Shift+Delete** stops it for everyone.
- **Screen control:** "Crimson, open Spotify and play my liked songs." **Control+Option+Esc** stops it instantly.
- **YouTube, apps and websites:** "Play the latest MrBeast video", "Close the video", "Open Notes".
- **Builds:** "Build me a tool that…" opens Claude Code in `projects/`.
- **New:** "Remember that…" (remembered between sessions), "What's the weather tomorrow?", "Take a note…",
  "What's on my groceries note?". Crimson also remembers the recent conversation after a restart.

Only one Crimson window listens and talks at a time: the newest one. Older windows step aside and can be closed.

## The simpler dashboard (replaced)

`python -m crimson serve` still runs the simpler Stage 4 dashboard described below, but Crimson Command is now the main app.

### Simple dashboard controls

- **Hold to talk:** hold the round button, or hold the **Space bar**, while you speak, then let go.
- **Hands-free:** tick it, and Crimson listens all the time. It replies when you pause, and ignores the mic while it's talking.
- **Wake word:** with hands-free on, tick it and Crimson only answers when you say its name: "Crimson, what's the time?",
  or "Crimson" on its own, then your question. Anything else is ignored and never shown.
- **Type** in the box as a fallback. Press **Esc** or **Stop** to cut Crimson off mid-sentence.
- **⚙ Voice:** choose the style (Butler: calm British; Hype: high-energy American), the voice, and the speed.
  In Chrome, Butler defaults to **Google UK English Male**, the voice the old Crimson used.
- The ring shows what Crimson is doing: standing by, listening, recording, transcribing, thinking, or speaking.

## What Crimson can do (skills)

Just ask naturally. Each skill is its own file in `crimson/skills/`.

| Skill | Try saying |
|---|---|
| Time and date | "What time is it?" or "What's the date?" |
| Weather (Open-Meteo, no key needed) | "What's the weather tomorrow?" or "Weather in Chicago?" Set your home city with `WEATHER_PLACE` in `.env`. |
| Open or quit apps | "Open Spotify." or "Quit Safari." |
| Notes (`~/Crimson/notes`) | "Take a note called groceries: eggs and milk." "What's on my groceries note?" "Search my notes for passport." |
| Memory | "Remember that my gym is at 6." "Forget the gym thing." |

**Memory:** facts you ask Crimson to remember are kept in `data/memory.json`, and the last 15 exchanges in
`data/history.json`, so Crimson picks up where you left off after a restart. They're plain files: open them to see
or edit what Crimson knows, or delete them to wipe its memory. Neither is ever committed to git.

**Adding a skill:** copy any file in `crimson/skills/`, change its `TOOLS`, and restart Crimson (`crimson restart`).

## The Crimson app

`/Applications/Crimson.app` is a small launcher for `scripts/run.sh`. If it ever breaks or goes missing, rebuild it with
`~/Crimson/scripts/make_app.sh`. That also re-adds the Dock icon and the Desktop shortcut. The icon is drawn by
`scripts/make_icon.py`, and the app's log is `logs/app.log`.

## Starting at login

Crimson starts by itself when you log in to the Mac, through `~/Library/LaunchAgents/com.crimson.start.plist`
(a copy is kept in `scripts/`). It runs `scripts/run.sh`; its log is `logs/login.log`.

- Turn it off: `launchctl bootout gui/$(id -u)/com.crimson.start`, then move the plist out of `~/Library/LaunchAgents`.
- Turn it back on: copy `scripts/com.crimson.start.plist` into `~/Library/LaunchAgents`, then
  `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.crimson.start.plist`.

## Backup

The code is backed up to a private GitHub repo: https://github.com/sappymushroom-stack/Crimson.
After you change something: `cd ~/Crimson && git add -A && git commit -m "what changed" && git push`.
Your `.env`, memory, notes and logs are never uploaded.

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
- `WEATHER_PLACE`, `NOTES_DIR`, `SKILLS_OFF`, `WAKE_WINDOW`: see `.env.example`.

## Common problems

- **"You have not agreed to the Xcode license agreements"**: run `sudo xcodebuild -license accept` in Terminal.
- **"Claude Code isn't signed in"**: run `claude auth login`.
- **The dashboard says OFFLINE**: the server stopped. Run `crimson restart` and check `logs/server.log`.
- **Crimson doesn't hear you**: check the microphone permissions above.
- **Two voices at once**: fixed. Only the Crimson window you used last talks; others say "Silent · active in another window". Close the extras if you like.
- **No voice in the dashboard**: open ⚙ Voice and make sure it isn't set to "Voice replies: off". Then click Test Voice.
- **`crimson: command not found`**: open a new Terminal window, or run `source ~/.zshrc`.
- **The wake word misses you**: Whisper sometimes mishears "Crimson". Speak the name clearly, or turn the wake word off.
- **Brain errors**: details are in `logs/claude-code.log`.
