"""Claude as the editor: reads what works on the account, looks at your videos, and decides what to post.

Runs Claude Code on your subscription (`claude -p`) with only the Read tool, inside the work folder,
so it can look at the contact-sheet images there and nothing else.
Model: CRIMSON_REELS_MODEL in .env (default opus).
"""
import glob
import json
import os
import re
import shutil
import subprocess
from pathlib import Path

from crimson import config

from . import store

MODEL = config.get("CRIMSON_REELS_MODEL", "opus")


def find_claude():
    home = Path.home()
    for p in (config.get("CLAUDE_EXE"), shutil.which("claude"), str(home / ".local/bin/claude"),
              str(home / ".claude/local/claude")):
        if p and os.access(p, os.X_OK):
            return p
    found = glob.glob(str(home / "Library/Application Support/Claude*/**/claude-code/*/claude"), recursive=True)
    return max(found) if found else None


def ask(prompt, folder, timeout=600):
    """Ask Claude; returns the JSON object from its reply."""
    exe = find_claude()
    if not exe:
        raise RuntimeError("Claude Code isn't installed.")
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)  # the subscription, never paid API credits
    out = subprocess.run(
        [exe, "-p", "--output-format", "json", "--model", MODEL, "--strict-mcp-config", "--tools", "Read",
         "--allowedTools", "Read", "--disable-slash-commands", "--no-session-persistence"],
        input=prompt, capture_output=True, text=True, timeout=timeout, cwd=folder, env=env)
    try:
        res = json.loads(out.stdout)
    except ValueError:
        raise RuntimeError((out.stderr or out.stdout or "Claude Code failed")[:300]) from None
    text = res.get("result") or ""
    if res.get("is_error"):
        raise RuntimeError(text[:300])
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise RuntimeError(f"Claude didn't answer in JSON: {text[:200]}")
    return json.loads(m.group(0))


def playbook():
    p = store.read(store.PROFILE, {})
    if not p:
        return ("No stats from the account yet. Use what generally does well on Instagram Reels: a strong first "
                "second, real moments, motion, 7-20 second clips, and a short caption.")
    return json.dumps({k: p[k] for k in p if k not in ("posts",)}, indent=1)


def shortlist(sheet, candidates, n=2):
    """Pick the n most promising videos from one numbered thumbnail sheet."""
    lines = [f"#{i + 1}: {c['date'][:10]}, {c['duration']:.0f}s, {c['orientation']}"
             f"{', favorite' if c['favorite'] else ''}{', ' + c['place'] if c['place'] else ''}"
             for i, c in enumerate(candidates)]
    prompt = f"""You run an Instagram account's Reels. Pick which camera-roll videos are worth turning into a Reel.

WHAT DOES WELL ON THIS ACCOUNT (from its own stats):
{playbook()}

Read the image {sheet.name}: one numbered thumbnail per video. The videos:
{chr(10).join(lines)}

Pick the {n} most likely to do well with this audience. Skip ones that look accidental, blurry, boring, private
(documents, screens, bathrooms, someone in distress), or that would embarrass the owner or other people.
Also skip videos that look saved from someone else's account rather than filmed by the owner: TikTok/Instagram
watermarks, another creator's username, or a finished edit that clearly isn't his. Reposting those breaks copyright.
If none are worth posting, return an empty list.
Reply with ONLY JSON: {{"picks": [numbers], "why": "one sentence"}}"""
    out = ask(prompt, sheet.parent)
    return [candidates[i - 1] for i in out.get("picks", []) if isinstance(i, int) and 1 <= i <= len(candidates)][:n]


def plan_edit(clips):
    """clips: [{'sheet': Path, 'duration': s, 'transcript': [...], 'meta': str}]. Returns the edit plan."""
    parts = []
    for i, c in enumerate(clips):
        words = " ".join(f"[{s['start']:.1f}s] {s['text']}" for s in c["transcript"])[:2500] or "(no speech)"
        parts.append(f"VIDEO {i + 1}: {c['meta']}, {c['duration']:.1f}s long. Frames: read {c['sheet'].name} "
                     f"(each frame is labeled with its time). Speech: {words}")
    prompt = f"""You are editing an Instagram Reel from the owner's camera roll.

WHAT DOES WELL ON THIS ACCOUNT (from its own stats):
{playbook()}

{chr(10).join(parts)}

Look at every frame sheet. Pick the ONE video most likely to do well, then plan the edit:
- start/end in seconds: the strongest stretch, starting right on the action (no slow lead-in). Usually 6-30s,
  shorter is better unless the speech needs more. Stay inside the video's length.
- hook: on-screen text for the first 2.5 seconds, max 7 words, that makes people stay. Empty string if the video
  speaks for itself.
- captions: true to burn in word-by-word captions of the speech (only if there is clear speech worth reading).
- caption: the Instagram caption, in the owner's voice, short, no cringe. hashtags: 3-6 relevant ones, no #.
- If neither video is worth posting, set "pick" to 0.
Reply with ONLY JSON:
{{"pick": 1, "start": 0.0, "end": 12.0, "hook": "", "captions": false, "caption": "", "hashtags": [], "title": "3-6 word name for this reel", "why": "one sentence"}}"""
    return ask(prompt, clips[0]["sheet"].parent)


def read_account(posts_text, folder):
    """Turn the scored post list into a playbook of what works."""
    prompt = f"""Here are an Instagram account's posts with their stats, best first. Score blends reach,
engagement rate and watch time, ranked against the account's own posts. Some thumbnails are saved in this
folder as thumb_<rank>.jpg; read them to see what the top and bottom posts look like.

{posts_text}

Work out what makes this account's posts do well or badly. Be specific to THIS account, not general advice.
Reply with ONLY JSON:
{{"summary": "2-3 sentences", "works": ["..."], "flops": ["..."], "best_length_s": [min, max],
 "hook_style": "...", "caption_style": "...", "hashtags": ["..."], "avoid": ["..."]}}"""
    return ask(prompt, folder)
