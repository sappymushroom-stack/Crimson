"""Crimson's long-term memory, kept in plain files you can read and edit yourself.

  data/memory.json    facts Crimson has been asked to remember ("remember that my gym is at 6")
  data/history.json   the last few exchanges, so a restart picks up where you left off

Both are gitignored. Delete them to wipe Crimson's memory.
"""
import json
import threading
import time

from . import config

MEMORY_FILE = config.DATA_DIR / "memory.json"
HISTORY_FILE = config.DATA_DIR / "history.json"
KEEP_EXCHANGES = int(config.get("MEMORY_KEEP_EXCHANGES", "15"))
_lock = threading.Lock()


def _read(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


# ------------------------------------------------------------------ facts
def facts():
    return [f["text"] for f in _read(MEMORY_FILE, [])]


def remember(text):
    text = text.strip()
    with _lock:
        items = _read(MEMORY_FILE, [])
        if any(f["text"].lower() == text.lower() for f in items):
            return "Already remembered."
        items.append({"text": text, "saved": time.strftime("%Y-%m-%d %H:%M")})
        _write(MEMORY_FILE, items)
    return f"Remembered: {text}"


def forget(text):
    """Forget every fact containing `text` (case-insensitive)."""
    with _lock:
        items = _read(MEMORY_FILE, [])
        keep = [f for f in items if text.lower() not in f["text"].lower()]
        _write(MEMORY_FILE, keep)
    gone = len(items) - len(keep)
    return f"Forgot {gone} item{'s' if gone != 1 else ''}." if gone else "Nothing matched, so nothing was forgotten."


def prompt_section():
    items = facts()
    if not items:
        return ""
    lines = "\n".join(f"- {t}" for t in items)
    return f"\n\nThings the user asked you to remember (from earlier sessions):\n{lines}"


# ------------------------------------------------------------------ conversation history
def load_history():
    h = _read(HISTORY_FILE, [])
    return [(r, t) for r, t in h if r in ("user", "assistant")][-KEEP_EXCHANGES * 2:]


def save_history(history):
    with _lock:
        _write(HISTORY_FILE, [list(x) for x in history[-KEEP_EXCHANGES * 2:]])
