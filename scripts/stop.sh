#!/bin/bash
# Stops the Crimson dashboard server.
PORT="$(grep -E '^PORT=' "$(dirname "$0")/../.env" 2>/dev/null | cut -d= -f2)"; PORT="${PORT:-7777}"
for pid in $(lsof -ti tcp:"$PORT" -sTCP:LISTEN 2>/dev/null); do
  if ps -p "$pid" -o command= | grep -q -E "crimson serve|command/server.py"; then kill "$pid" && echo "Crimson stopped."; fi
done
