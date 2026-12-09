# Crimson: project context

A personal, voice-first, Jarvis-style assistant on a MacBook (Apple Silicon). The owner edits and runs this code themselves, so keep it simple, readable, and modular.

## Main app: Crimson Command (restored old build)
The user wants Crimson to look, sound and behave exactly like the original build, so the main app is the restored old build in `command/`:
- `command/index.html` is the whole UI: boot screen, agent roster, core, rundown, builds, voice style/voice menus, and the ▶ Change voice button. It holds the personality prompt (partner to Brodie; may say "sir" now and then: this is the user's choice), always-on Chrome speech recognition with the "Crimson" wake word, and the JSON action protocol.
- `command/server.py` (stdlib http.server, port 7777) serves the page and calls Claude (`/api/ask`, warm Claude Code session) and runs actions (`/api/action`): open_url, play_video/close_video (YouTube), open_app, send_message/confirm_send/cancel_send (Messages drafts), call/confirm_call/cancel_call/hang_up (FaceTime audio or iPhone calls: Crimson reads back the name and number and dials only after a plain yes, which the server checks itself; every attempt goes to logs/calls.log; CRIMSON_CALL_VIA=iphone|facetime in .env; `crimson hangup` ends a call), control/stop_control (screen control through hands/CrimsonHands.app), autoreply_on/off (projects/lebron-auto-reply), and build.
- Added on top of the old build: remember/forget (crimson/memory.py), weather and notes lookups (run server-side in `ask_with_lookups`, then Claude is asked again with the results), take_note, conversation history that persists (`/api/memory` → data/command_history.json), and the one-window rule (`/api/claim` + `/api/speaker`, plus the old BroadcastChannel).
- `scripts/run.sh` starts `command/server.py` with the venv Python. Crimson.app runs run.sh. It brings Crimson's window forward only if a page is really open (`/api/window`: pages check in via `/api/speaker?id=` and say goodbye with `/api/bye`); otherwise it opens a new Chrome --app window, because Chrome keeps running after its last window is closed.
- Agents data comes from data/agents.json (written by an external hourly sync).
- Contacts + Messages: `crimson/people.py` syncs every contact and each Messages thread's last 30 days (with a one-line Claude summary per thread) into data/people.json (gitignored, chmod 600). The server runs it about once a day (`sync_daily` thread), on the `sync_people` action, or with `crimson sync`. It runs inside the server because the server has the Contacts/Full Disk Access permissions.
- Read access to the Mac is lookups only (people, search_messages, read_file, find_files); `is_secret` keeps .env, ~/.ssh, Keychains, keys and browser cookies off-limits. Changes go through `run`, which runs the command right away with no read-back (user's choice, Nov 29 2026; logs/commands.log). sudo, disk-wiping and .env commands are still refused (RUN_BLOCKED). Calls and message sends still need a yes.
- Cursor trail (Nov 29 2026): the `#trail` canvas at the end of command/index.html draws fading crimson sparks behind the mouse; it's off when the Mac has Reduce Motion on.
- Interrupting: saying "Crimson" anywhere in a phrase while it talks cuts it off, unless those words are part of what Crimson is saying (echo check).
- Listening sessions (Nov 30 2026, user's request: "listen to everything I say, no more ignoring me"): hearing the name (even mid-sentence or at the end) starts collecting, across pauses, until he's quiet for TALK_GAP_MS (2.5 s); then it all goes to `ask` as one request. After each reply the conversation stays open for CONVO_MS (30 s) with no name needed (late echoes of Crimson's last line are dropped). Anything said while it's thinking is queued (`queuedAsk`) and asked right after. Constants sit above `onPhrase` in command/index.html.
- Layout (user's request, Nov 2026): spatial HUD. A starfield plus the core in the middle, with the agents orbiting it (`placeAgents`). Rundown sits on the left, detail and builds on the right, voice and console under the core. The colors, fonts, boot screen and voices are the old build's.
- 3D HUD (Nov 28 2026): the orbit is a projected 3D ring (`placeAgents`: far agents pass behind the core via the `links`/`linksFront` canvases, plus two gyroscope rings). Drag to spin (with momentum) or tilt; ⟲ Reverse orbit and Reset view sit under it (direction and tilt saved in localStorage). Side columns angle in toward the core on wide screens. Header has an Open Claude button (open_app Claude, falls back to claude.ai). The left sidebar's "Thought for today" shows a random philosopher quote (QUOTES) on every open, never the same one twice in a row.
- Self-edit (Nov 29 2026): the `restyle` action ("Crimson, make yourself blue") runs Claude Code (Read/Edit/Grep only, CRIMSON_RESTYLE_MODEL, default opus) on a COPY of command/index.html in ~/Library/Application Support/Crimson/restyle. `restyle_check` refuses the result if it changed the protected prompt text (You are Crimson, the AI voice … Reply with ONLY), removed key functions/API calls, changed the script tags, or cut >20% of the page. Then the old page is backed up to data/restyle/ (last 20), the new one is swapped in atomically, and the page reloads (`watchRestyle` polls GET /api/restyle). `undo_restyle` restores the newest backup; `stop_restyle` cancels. Log: logs/restyle.log.
- Instagram Reels bot (Nov 30 2026): `crimson/reels/` (see its __init__ docstring and SETUP.md). Official Instagram API (Creator account, IG_ACCESS_TOKEN in .env), never an unofficial login. Reads past posts + insights, scores them and has Claude write a playbook (data/reels/profile.json); picks videos from the WHOLE camera roll (user's choice) via osxphotos thumbnails, exports through the Photos app (videos are iCloud-only; PhotoKit is denied), Claude plans the cut/hook/caption, ffmpeg (imageio-ffmpeg) renders 1080x1920. User chose: ask before each post at first, then switch to auto (`reels_auto`); 2-3 posts a day (per_day 3) at learned best hours. Server runs `reels_bot.run_forever`; actions reel_show/reel_approve/reel_reject/reel_make/reels_auto/reels_pause/reels_resume/reels_sync, lookup reels_status; CLI `crimson reels ...`; log logs/reels.log.
- YouTube clipper bot (Dec 8 2026): `crimson/clipper/` (see its __init__ docstring and SETUP.md). Clips IShowSpeed, Adin Ross, N3on, Kai Cenat (list in data/clipper/settings.json) from their OWN streams only (YouTube/Kick/Twitch via yt-dlp in the venv, deno for YouTube); other channels' viral clips are read as trend signals only (scout.py), never downloaded. Finds moments by loudness spikes + YouTube's "most replayed" heatmap, Whisper on those windows, Claude picks and plans; ffmpeg renders 9:16 Shorts (faces.py: Apple Vision face tracking moves the crop with the streamer, or facecam-on-top/game-below for a corner facecam; else fill/blur; yellow word captions) and a weekly 16:9 compilation with chapters + thumbnail. Posting (user's choice, Dec 8 2026: "upload the videos as soon as I approve them"): `upload browser` + `post_on_approve` on. studio.py drives YouTube Studio in Crimson's own Chrome profile (Application Support/Crimson/clipper/chrome, CDP on 127.0.0.1:9333, Playwright connect_over_cdp), public right away; `crimson clips login` to sign in again. Channel: BrodieWilliams_fit (UCqhCIEXYKfDmEv29HiWEq-A). Other modes: manual (~/Movies/Crimson Clips + clipboard) and api (private until Google's audit). Weekly review (learn.py) compares views to our median, Claude rewrites data/clipper/playbook.json (streamer weights, hours, styles, one experiment). Approval first, `clips_auto` to stop asking. Server runs `clips_bot.run_forever`; actions clip_show/clip_approve/clip_reject/clip_make/clips_auto/clips_pause/clips_resume/clips_scout/clips_learn, lookup clips_status; CLI `crimson clips ...`; log logs/clipper.log.
- The auto-reply bot respects its kill switch file `projects/lebron-auto-reply/killed`; the server's `ar_resume` won't restart the bot while that file exists.

## Layout (the crimson/ package: memory, skills, and the terminal modes)
- `crimson` (an alias in ~/.zshrc pointing at `scripts/crimson`) is the entry point. With no argument it runs `scripts/run.sh`, which starts `command/server.py` in the background (logs/server.log) and opens a Chrome `--app` window using `browser-profile/`. `crimson stop|restart|talk|chat|voices|say` are the other commands.
- `crimson/` is the Python package. Run it with `.venv/bin/python -m crimson <cmd>`.
  - `server.py` + `web/` are the simpler Stage 4 dashboard, which has been REPLACED by `command/` as the main app (it's still runnable with `python -m crimson serve` if command/ isn't running). It's FastAPI backend: FastAPI and one WebSocket (`/ws`) on 127.0.0.1:PORT (7777). The page sends text or 16 kHz int16 PCM; the server transcribes and streams `delta` events back. Origins other than localhost are refused. Only one window is the "speaker" (it speaks and listens hands-free): the newest, or the one used last. Others show the transcript only, so two open windows never mean two voices.
  - `config.py` reads `.env`. Real environment variables take priority.
  - `brain.py`: Claude Code runs in `~/Library/Application Support/Crimson/brain`. That folder must stay outside ~/Crimson, or Claude Code reads this CLAUDE.md as context.
  - `brain.py` holds the swappable backends `claude-code` (the default: the Claude subscription through a warm `claude -p` stream-json process) and `api` (the Anthropic SDK, `claude-opus-5-5`). It keeps the conversation history.
  - `personality.md` is the system prompt. Replies are spoken, so they are short and contain no markdown.
  - `stt.py`: `Listener` uses energy-based voice detection with sounddevice at 16 kHz, then a swappable engine (`faster-whisper`, base.en, int8 on CPU). The mic is off while Crimson speaks, so there's no echo.
  - `__main__.py`: the commands `talk` (the default, hands-free), `chat`, `voices`, and `say`.
  - `memory.py` holds facts (data/memory.json) and the last 15 exchanges (data/history.json). Both are gitignored, injected into the system prompt, and the history is reloaded on start.
  - `skills/` has one module per skill. A module exports `TOOLS = {name: (description, fn)}` and/or `context()`. Claude calls a tool by writing `<<name {json}>>`; `Brain.stream` hides that text, runs it through `skills.run_calls`, and loops (up to 4 rounds). The skills are clock (context only), weather (Open-Meteo), apps (open/quit, Applications folders only), notes (~/Crimson/notes, gitignored), and remember (memory).
  - `wake.py` is a transcript-based wake word ("Crimson" plus common mishearings). It applies only to hands-free audio: the dashboard sends `{"type":"audio","source":"handsfree"}` before the PCM, and the terminal uses `talk --wake`. Saying just the name arms it for WAKE_WINDOW seconds.
  - `tts.py`: `Voice` speaks each reply sentence by sentence while it streams. Engines: `say` (the default: the macOS voice in SAY_VOICE, which is Daniel, British male) and `fish` (optional; Fish Audio PCM streaming through `audio.py`).
  - Voice choice: the user does NOT want a Jarvis clone. They want the old build's voice, which was Chrome's "Google UK English Male" (Web Speech API). The dashboard (Stage 4) should speak in the browser with that voice. In the terminal, Daniel is the closest match.
- `web/` (index.html, app.js, style.css) is the HUD. The browser owns the mic (an AudioWorklet at 16 kHz, push-to-talk, and hands-free energy voice detection) and speaks with speechSynthesis, using the Chrome/macOS voices chosen in ⚙.
- `.env` holds the real keys. It is gitignored. Never print it, and never ask the user to paste keys into chat.
- The venv is `.venv/` (Python 3.12 from uv, not system Python).

## Not part of this repo (gitignored, but live: don't move or break them)
- `projects/lebron-auto-reply/` is an auto-reply bot that runs in the background, with a kill switch app.
- `hands/CrimsonHands.app` is the old screen-control helper and its kill switch.
- `browser-profile/` and `data/agents.json` belong to the old build.
- `_old/` holds the previous single-file build (server.py and index.html on port 7777), kept for reference.

## Mac app
- `/Applications/Crimson.app` is an osacompile AppleScript applet that runs `scripts/run.sh`; it has a ~/Desktop/Crimson symlink and is pinned to the Dock. Rebuild it with `scripts/make_app.sh`, which also redoes the symlink, the Dock pin and the Spotlight registration. The previous copy goes to `_old/Crimson-previous.app`.
- `run.sh` also arms the old kill switches (CrimsonHands and AutoReplyKill), as the old start-crimson.sh did.
- `~/Library/LaunchAgents/com.crimson.start.plist` starts Crimson at login (the user asked for this). It runs `scripts/run.sh`, logs to logs/login.log, and has AbandonProcessGroup set so the server survives after the job exits. A copy is in `scripts/`; the old version is in `_old/`.

## Backup
- Private GitHub repo: https://github.com/sappymushroom-stack/Crimson (remote `origin`, branch `main`). Commit after each working milestone, then `git push`.
- `gh` (GitHub CLI) is at ~/.local/bin/gh and signed in. Git uses it for HTTPS credentials.

## Mac quirks
- The Xcode license may not be accepted, which blocks `/usr/bin/git` and `/usr/bin/python3`. Until it is, use `/Library/Developer/CommandLineTools/usr/bin/git`.
- There is no Homebrew yet.

## Build stages
1. Terminal text chat: done.
2. Spoken replies: done (Mac `say` with Daniel; Fish is optional).
3. Hands-free speech-to-text (faster-whisper): done.
4. Web dashboard HUD: done.
5. Extras: done (wake word, memory, skills).

## Next ideas
- A dedicated wake-word engine (Porcupine) if transcript-based waking uses too much CPU.
- More skills: calendar, music control, timers and reminders.
