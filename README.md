# Crimson

A voice-first, Jarvis-style assistant that runs on this Mac.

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
| `crimson sync` | Refresh Crimson's copy of your Contacts and Messages |
| `crimson hangup` | End the call Crimson started |
| `crimson reels` / `clips` / `leads` / `cars` / `ads` | The bots (each has its own SETUP.md or help) |

## Crimson Command (the main app)

What it can do:

- **Hands-free:** the mic stays on while Crimson is open. Say **"Crimson"** and then your request, e.g. "Crimson, what is
  FORGE doing?" After Crimson asks you something, just answer. "Crimson, go to sleep" stands it down.
- **Voices:** click **▶ Change voice** under the core to hear the next voice. There are over 25 to cycle through. Or pick
  one from the menu. The **Style** menu switches between Hype and Butler.
- **Messages:** "Text Mom I'm on my way." Crimson opens Messages with the text typed in, reads it back, and only sends it
  when you say yes. WhatsApp, Slack and Discord work through screen control, the same way.
- **Auto-reply:** "Turn on auto-reply for LeBron" or "Stop auto-reply." **Control+Shift+Delete** stops it for everyone.
- **Screen control:** "Crimson, open Spotify and play my liked songs." **Control+Option+Esc** stops it instantly.
- **YouTube, apps and websites:** "Play the latest MrBeast video", "Close the video", "Open Notes".
- **Build with it:** "Let's build an app for..." Crimson talks the idea through, then starts its own Claude agent, which writes and
  tests it in `projects/<name>` and tells you when it's done. "Tell the gym app agent to add a timer" gives it more work.
- **Your own agents:** "Make me an agent that..." "What are my agents doing?" "Stop the gym app agent." "Open it in Terminal"
  lets you take over. Records are in `data/agents_own.json`, and each agent's steps in `logs/agents/`.
- **Changes to your Mac:** "Turn on dark mode", "Move my screenshots into a folder", "Clean up my Downloads".
- **Memory, weather, notes:** "Remember that…" (remembered between sessions), "What's the weather tomorrow?", "Take a note…",
  "What's on my groceries note?". Crimson also remembers the recent conversation after a restart.

Only one Crimson window listens and talks at a time: the newest one. Older windows step aside and can be closed.

**Memory:** facts you ask Crimson to remember are in `data/memory.json`. Open it to see or edit them, or delete it to wipe them.

**What Crimson knows about itself** (its personality and every action it can take) is in `command/prompt.md`. Edit it, then run
`crimson restart`.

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

The first time you open it, Chrome asks to use the microphone. Click **Allow**. If you blocked it by mistake, click the mic icon
in the address bar and choose Allow. If it still never hears you, open **System Settings → Privacy & Security → Microphone**,
switch on **Google Chrome**, then quit Chrome (Cmd+Q) and reopen it.

## Settings (`.env`, all optional)

- `CRIMSON_CHAT_MODEL`: what answers you: `haiku` (the default, fastest), `sonnet`, or `opus`.
- `CRIMSON_AGENT_MODEL`: what Crimson's agents run on (default `sonnet`). `CRIMSON_AGENTS_AT_ONCE`: how many work at once (default 2).
- `WHISPER_MODEL`: speech-to-text for the video bots.
- `PORT`, `WEATHER_PLACE`, `NOTES_DIR`: see `.env.example`.

## Common problems

- **"You have not agreed to the Xcode license agreements"**: run `sudo xcodebuild -license accept` in Terminal.
- **"Claude Code isn't signed in"**: run `claude auth login`.
- **The dashboard says OFFLINE**: the server stopped. Run `crimson restart` and check `logs/server.log`.
- **Crimson doesn't hear you**: check the microphone permissions above.
- **No voice**: make sure the voice menu under the core isn't set to "Voice replies: off".
- **`crimson: command not found`**: open a new Terminal window, or run `source ~/.zshrc`.
