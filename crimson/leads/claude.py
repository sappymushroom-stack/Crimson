"""One-shot questions to Claude Code (the subscription). Web pages and emails from strangers go into these prompts, so
Claude gets no tools at all here, or only web search: nothing in them can touch the Mac."""
import json
import os
import re
import subprocess
import tempfile

from crimson import config
from crimson.reels.director import find_claude

MODEL = config.get("CRIMSON_LEADS_MODEL", "opus")


class ClaudeDown(RuntimeError):
    """Claude can't answer anyone right now (signed out, usage limit, no internet): not this business's fault."""


def ask_text(prompt, web=False, timeout=900, images=()):
    """images: JPEGs as base64, shown to Claude inside the message (so it still needs no tools)."""
    exe = find_claude()
    if not exe:
        raise RuntimeError("Claude Code isn't installed.")
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)   # the subscription, never paid API credits
    cmd = [exe, "-p", "--output-format", "json", "--model", MODEL, "--strict-mcp-config",
           "--tools", "WebSearch" if web else "", "--disable-slash-commands", "--no-session-persistence"]
    if web:
        cmd += ["--allowedTools", "WebSearch"]
    if images:
        cmd[cmd.index("json")] = "stream-json"
        cmd += ["--input-format", "stream-json", "--verbose"]
        parts = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": i}} for i in images]
        prompt = json.dumps({"type": "user", "message": {"role": "user", "content": parts + [{"type": "text", "text": prompt}]}}) + "\n"
    with tempfile.TemporaryDirectory() as empty:
        out = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=timeout, cwd=empty, env=env)
    try:
        res = json.loads(out.stdout.strip().split("\n")[-1] if images else out.stdout)
    except ValueError:
        raise RuntimeError((out.stderr or out.stdout or "Claude Code failed")[:300]) from None
    if res.get("is_error"):
        why = str(res.get("result"))[:300]
        down = re.search(r"authenticat|log ?in|limit|api error|overloaded|connect", why, re.I)
        raise (ClaudeDown if down else RuntimeError)(why)
    return res.get("result") or ""


def ask(prompt, web=False, timeout=900, images=()):
    """Same, but returns the JSON object in the answer."""
    text = ask_text(prompt, web, timeout, images)
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        raise RuntimeError(f"Claude didn't answer in JSON: {text[:200]}")
    return json.loads(m.group(0))
