#!/bin/bash
# Starts Crimson's dashboard server (if it isn't already running) and opens it in its own Chrome window.
HERE="$(cd "$(dirname "$0")/.." && pwd)"
cd "$HERE" || exit 1
PORT="$(grep -E '^PORT=' .env 2>/dev/null | cut -d= -f2)"; PORT="${PORT:-7777}"
URL="http://localhost:$PORT"
mkdir -p logs

# Arm the kill switches from the older Crimson pieces, as the old launcher did (each runs once, in the background).
#   Control+Option+Esc stops screen control; Control+Shift+Delete stops the auto-reply bot.
if [ -d "$HERE/hands/CrimsonHands.app" ] && ! pgrep -f "CrimsonHands.app/Contents/MacOS/hands killswitch" >/dev/null; then
  open -g -a "$HERE/hands/CrimsonHands.app" --args killswitch
fi
AR_KILL="$HERE/projects/lebron-auto-reply/AutoReplyKill.app"
if [ -d "$AR_KILL" ] && ! pgrep -f "AutoReplyKill.app/Contents/MacOS/autoreply-kill" >/dev/null; then
  open -g -a "$AR_KILL"
fi

if ! nc -z 127.0.0.1 "$PORT" 2>/dev/null; then
  echo "Starting Crimson..."
  nohup "$HERE/.venv/bin/python" "$HERE/command/server.py" >> logs/server.log 2>&1 &
  for _ in $(seq 1 60); do nc -z 127.0.0.1 "$PORT" 2>/dev/null && break; sleep 0.25; done
fi
if ! nc -z 127.0.0.1 "$PORT" 2>/dev/null; then
  echo "Crimson didn't start. Last lines of logs/server.log:"; tail -20 logs/server.log; exit 1
fi

# Its own Chrome window (same profile as the old Crimson, so the mic permission carries over).
# The autoplay flag lets Crimson speak without a click first.
# If Crimson's window is already open, bring it to the front instead of opening a second one.
WIN_PID="$(pgrep -f -- "--user-data-dir=$HERE/browser-profile" | head -1)"
if [ -n "$WIN_PID" ] && [ -z "$CRIMSON_NO_WINDOW" ] && \
   osascript -e "tell application \"System Events\" to set frontmost of (first process whose unix id is $WIN_PID) to true" >/dev/null 2>&1; then
  echo "Crimson is already open: brought its window to the front."
  exit 0
fi

if [ -d "/Applications/Google Chrome.app" ] || [ -d "$HOME/Applications/Google Chrome.app" ]; then
  [ -n "$CRIMSON_NO_WINDOW" ] || open -na "Google Chrome" --args --app="$URL" --user-data-dir="$HERE/browser-profile" \
    --autoplay-policy=no-user-gesture-required --no-first-run --no-default-browser-check --window-size=1400,900
else
  open "$URL"
fi
echo "Crimson is running at $URL  (stop it with: $HERE/scripts/stop.sh)"
