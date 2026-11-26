"""Settings for Crimson, read from ~/Crimson/.env (real environment variables win)."""
import os
from pathlib import Path  # noqa: F401  (brain.py uses config.Path)

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
LOG_DIR = ROOT / "logs"
DATA_DIR = ROOT / "data"
WEB_DIR = ROOT / "web"


def _load_env_file(path):
    values = {}
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, val = line.split("=", 1)
                values[key.strip()] = val.strip().strip('"').strip("'")
    return values


_FILE = _load_env_file(ENV_FILE)


def get(key, default=""):
    return os.environ.get(key) or _FILE.get(key) or default


def has(key):
    """True when a real value is set (not blank, not a placeholder)."""
    v = get(key)
    return bool(v) and "your" not in v.lower()


BRAIN = get("CRIMSON_BRAIN", "claude-code").lower()
CHAT_MODEL = get("CRIMSON_CHAT_MODEL", "haiku")
API_MODEL = get("CRIMSON_API_MODEL", "claude-opus-5-5")
PORT = int(get("PORT", "7777"))
