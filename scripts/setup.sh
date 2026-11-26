#!/bin/bash
# One-time setup on a Mac: Python venv, packages, .env, and the `crimson` command.
set -e
HERE="$(cd "$(dirname "$0")/.." && pwd)"
cd "$HERE"
UV="$(command -v uv || echo "$HOME/.local/bin/uv")"
if [ ! -x "$UV" ]; then
  echo "Installing uv (Python manager)..."; curl -LsSf https://astral.sh/uv/install.sh | sh; UV="$HOME/.local/bin/uv"
fi
[ -d .venv ] || "$UV" venv --python 3.12 .venv
"$UV" pip install --python .venv/bin/python -r requirements.txt
[ -f .env ] || { cp .env.example .env; chmod 600 .env; echo "Created .env (add your own values to it)."; }
if ! grep -q 'alias crimson=' "$HOME/.zshrc" 2>/dev/null; then
  printf '\n# Crimson assistant\nalias crimson="$HOME/Crimson/scripts/crimson"\n' >> "$HOME/.zshrc"
  echo "Added the 'crimson' command. Open a new Terminal window to use it."
fi
echo "Done. Run: crimson"
