"""Read and take notes: plain text/markdown files in ~/Crimson/notes (or NOTES_DIR in .env)."""
import re
import time
from pathlib import Path

from .. import config

NOTES = Path(config.get("NOTES_DIR") or config.ROOT / "notes").expanduser()


def _files():
    NOTES.mkdir(parents=True, exist_ok=True)
    return sorted((p for p in NOTES.rglob("*") if p.suffix.lower() in (".md", ".txt")),
                  key=lambda p: p.stat().st_mtime, reverse=True)


def _find(name):
    key = name.lower().strip()
    files = _files()
    for p in files:
        if p.stem.lower() == key:
            return p
    for p in files:
        if key in p.stem.lower():
            return p
    return None


def list_notes():
    files = _files()
    if not files:
        return "There are no notes yet."
    return "Notes, newest first: " + ", ".join(p.stem for p in files[:30])


def read_note(name):
    p = _find(name)
    if not p:
        return f"No note called {name}. " + list_notes()
    text = p.read_text(encoding="utf-8", errors="replace")
    return f"{p.stem}:\n{text[:4000]}" + ("\n(note continues)" if len(text) > 4000 else "")


def search_notes(words):
    hits = []
    for p in _files():
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            if words.lower() in line.lower():
                hits.append(f"{p.stem}: {line.strip()}")
    return "\n".join(hits[:15]) if hits else f"Nothing in the notes mentions {words}."


def take_note(title, text):
    safe = re.sub(r"[^\w\- ]", "", title).strip()[:60] or time.strftime("note %Y-%m-%d %H%M")
    p = NOTES / f"{safe}.md"
    NOTES.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as f:
        f.write(f"{text.strip()}\n")
    return f"Saved to the note {safe}."


TOOLS = {
    "list_notes": ("list the user's notes. no args", list_notes),
    "read_note": ('read a note. args: {"name": "note name"}', read_note),
    "search_notes": ('find lines in notes. args: {"words": "what to look for"}', search_notes),
    "take_note": ('add to a note (creates it if new). args: {"title": "note name", "text": "what to write"}', take_note),
}
