"""Claude as the clip editor. Runs Claude Code on the subscription (`claude -p`) with only the Read tool,
inside a work folder, so it can look at the frame sheets there and nothing else.
Model: CRIMSON_CLIPPER_MODEL in .env (default opus).
"""
import json
import os
import re
import subprocess

from crimson import config
from crimson.reels.director import find_claude

from . import store
from .music import GENRES, MOODS

MODEL = config.get("CRIMSON_CLIPPER_MODEL", "opus")

STYLE = """HOW THE BIG CLIP CHANNELS DO IT (your starting point; the playbook below overrides it):
- The first second IS the clip: start on the reaction, the punchline setup, or mid-chaos. No intros, no lead-in.
- Shorts: 15-45s, one moment, ends right after the payoff (no dead air after the laugh).
- On-screen hook for the first ~2.5s: a few punchy words that create a question ("HE DIDN'T KNOW SHE WAS LISTENING").
- Big bold word-by-word captions in the middle-lower area; the word being said pops in yellow.
- Titles: short, curiosity or reaction ("Speed Got CAUGHT Lying 😭"), name the streamer, no clickbait that the clip
  doesn't pay off. One or two emojis at most.
- What travels: big reactions, fights/arguments, celebrity or other-streamer cameos, wins/losses, pranks, wholesome
  surprises, IRL chaos, funny lines. What doesn't: menus, waiting, quiet gameplay, inside jokes needing context.
- Avoid clips where copyrighted music is the main thing playing (it gets claimed), slurs, gambling/casino
  segments (YouTube limits them), and anything sexual or mocking a private person (bystanders, kids)."""


def ask(prompt, folder, timeout=900):
    """Ask Claude; returns the JSON object from its reply."""
    exe = find_claude()
    if not exe:
        raise RuntimeError("Claude Code isn't installed.")
    env = dict(os.environ)
    env.pop("ANTHROPIC_API_KEY", None)  # the subscription, never paid API credits
    out = subprocess.run(
        [exe, "-p", "--output-format", "json", "--model", MODEL, "--strict-mcp-config", "--tools", "Read",
         "--allowedTools", "Read", "--disable-slash-commands", "--no-session-persistence"],
        input=prompt, capture_output=True, text=True, timeout=timeout, cwd=str(folder), env=env)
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
    p = store.read(store.PLAYBOOK, {})
    if not p:
        return "No results from our own channel yet. Go with the style above."
    keep = {k: p[k] for k in p if k not in ("history",)}
    return json.dumps(keep, indent=1)[:5000]


def trends(streamer=None):
    t = store.read(store.TRENDS, {})
    if not t:
        return "No trend scan yet."
    s = t.get("streamers", {}).get(streamer, {}) if streamer else {}
    parts = [f"Overall this week: {t.get('summary', '')}"]
    if s:
        parts.append(f"{streamer} this week: {s.get('summary', '')}")
        parts.append("Top clips other channels posted of him this week (views, length, title):\n" + "\n".join(
            f"  {c['views']:,} views, {c['duration'] or '?'}s: {c['title']}" for c in s.get("top", [])[:12]))
    return "\n".join(parts)


def _windows_text(windows):
    rows = []
    for i, w in enumerate(windows):
        words = " ".join(f"[{s['start']:.0f}s] {s['text']}" for s in w["transcript"])[:1800] or "(no clear speech)"
        rows.append(f"WINDOW {i + 1}: {w['start']:.0f}s-{w['end']:.0f}s of the stream. Signals: {w['why']}.\n"
                    f"  Speech: {words}")
    return "\n\n".join(rows)


def rules(streamer):
    """Extra rules for this streamer (e.g. a clipping campaign's requirements), from settings.json."""
    r = store.settings()["streamers"].get(streamer, {}).get("rules", "")
    return f"\nRULES FOR {streamer.upper()} CLIPS (a paid clipping campaign; breaking one gets the clip rejected):\n{r}\n" if r else ""


def pick_moments(streamer, stream, windows, folder, n=3):
    """Text-only pass: which windows hold real clips, and roughly where."""
    prompt = f"""You run a YouTube Shorts clip channel. You're going through a {streamer} stream to find clips.
Stream: "{stream['title']}" ({stream['duration'] / 3600:.1f} hours).

{STYLE}
{rules(streamer)}
WHAT WORKS ON OUR CHANNEL (our own results; follow this over general advice):
{playbook()}

WHAT'S GOING VIRAL RIGHT NOW:
{trends(streamer)}

The hottest windows of the stream (loud reactions and what viewers rewatched), with their speech (times are
seconds into the stream):

{_windows_text(windows)}

Pick up to {n} moments that would make strong Shorts. Rate each 1-10 honestly for how viral it could go; only
keep 6+. For each, give rough start/end seconds in the stream (a bit wider than the clip, it gets trimmed later).
Note if it matches a trend above. If none are good, return an empty list.
Reply with ONLY JSON:
{{"moments": [{{"window": 1, "start": 0, "end": 0, "score": 7, "what": "one line of what happens", "trend": ""}}]}}"""
    return ask(prompt, folder).get("moments", [])


def plan_short(streamer, clip, folder, experiment=""):
    """With the frames in view: the exact cut and everything that goes on screen and on YouTube."""
    words = " ".join(f"[{s['start']:.1f}s] {s['text']}" for s in clip["transcript"])[:3000] or "(no clear speech)"
    exp = f"\nTHIS WEEK'S EXPERIMENT (try it on this one, it gets measured): {experiment}\n" if experiment else ""
    prompt = f"""You're editing a YouTube Short from a {streamer} stream for a clip channel.

{STYLE}
{rules(streamer)}
WHAT WORKS ON OUR CHANNEL:
{playbook()}

WHAT'S GOING VIRAL RIGHT NOW:
{trends(streamer)}
{exp}
THE FOOTAGE: {clip['duration']:.1f}s long (times below are seconds into THIS footage). What happens: {clip['what']}
Frames: read {clip['sheet'].name} (each frame is labeled with its time; the stream is 16:9).
Speech: {words}

Plan the Short:
- start/end (seconds in this footage): start right on the action, end right after the payoff. 12-58s.
- layout: "fill" crops the 16:9 stream to fill the phone screen (best when one person/face is the focus);
  "blur" shows the whole 16:9 frame across the middle on a blurred copy (best when the whole frame matters,
  e.g. two people far apart, gameplay, a facecam in a corner).
- focus: for "fill", where the action is across the frame, 0.0 = left edge, 0.5 = center, 1.0 = right edge.
  (The editor tracks the streamer's face itself and switches to facecam-over-gameplay when it sees one;
  focus is only the fallback when no face is found.)
- hook: on-screen text for the first 2.5s, max 6 words, UPPERCASE ok. "" if the first second speaks for itself.
- captions: true to burn in word-by-word captions (almost always true when people talk).
- music: copyright-free background music from YouTube's Audio Library, mixed UNDER the stream audio (it ducks
  when people talk). Use it only when it makes the clip land harder for this audience: emotional or wholesome
  moments (Sad / Inspirational / Romantic), hype or chaos (Funky / Bright / Angry / Dark), suspense (Dramatic),
  long quiet stretches. Skip it when the stream audio is already non-stop loud, when music is already playing
  in the stream, or when it would undercut a joke's timing. Match the meaning and emotion of the moment.
  mood: one of {", ".join(MOODS)}. genre: one of {", ".join(GENRES)} (Hip Hop & Rap and Dance & Electronic
  suit most streamer clips; Cinematic for emotional ones). volume: "low" (talking-heavy), "medium", "high"
  (few words). If the playbook below says what music works on our channel, follow it.
- title: the YouTube title, under 70 characters, names {streamer}. description: 1-2 lines. tags: 5-10.
- score: 1-10, how well you think it will do. If it's not actually good, set "keep": false.
Reply with ONLY JSON:
{{"keep": true, "start": 0.0, "end": 30.0, "layout": "fill", "focus": 0.5, "hook": "", "captions": true,
 "music": {{"use": false, "mood": "", "genre": "", "volume": "low", "why": ""}},
 "title": "", "description": "", "tags": [], "score": 7, "why": "one sentence"}}"""
    return ask(prompt, folder)


def plan_long(moments, folder):
    """Pick and order the moments for this week's long-form compilation."""
    rows = "\n".join(f"#{i + 1}: {m['streamer']}, {m.get('seconds', 0):.0f}s, score {m.get('score', '?')}"
                     f"{', ALREADY A SHORT that got ' + str(m['short_views']) + ' views' if m.get('short_views') is not None else ''}: "
                     f"{m['what']}" for i, m in enumerate(moments))
    prompt = f"""You run a streamer clip channel on YouTube. Build this week's long-form video (8-15 minutes) from
the moment bank below: the best moments found in this week's streams.

WHAT WORKS ON OUR CHANNEL:
{playbook()}

WHAT'S GOING VIRAL RIGHT NOW:
{trends()}

{rows}

Choose 8-20 moments and their order: open with the single strongest one (the first 30 seconds decide if people
stay), keep the energy up, save a big one for the end. One streamer or a mix, whatever makes the best video.
Write a title (under 70 characters, like "Speed's MOST CHAOTIC Week Yet 😭"), a description (2-3 lines, then
credits get added), 8-15 tags, a short label for each moment (shown on screen, max 5 words), and the thumbnail
text (max 4 words). If there aren't enough good moments, set "keep": false.
Reply with ONLY JSON:
{{"keep": true, "order": [1, 2], "labels": ["..."], "title": "", "description": "", "tags": [], "thumb_text": "",
 "thumb_moment": 1, "why": "one sentence"}}"""
    return ask(prompt, folder)


def review(report_text, folder):
    """The weekly review: what to keep doing, what to fix."""
    prompt = f"""You run a streamer clip channel on YouTube (Shorts + weekly long-form). Here is how our videos
did. "vs avg" compares each video's views to our channel's median for videos of the same kind and age, so 2.0x
means twice our normal and 0.3x means it flopped.

{report_text}

THE PLAYBOOK WE USED THIS WEEK:
{playbook()}

Some videos include raw text from their YouTube Studio analytics pages (retention, "viewed vs swiped away",
average view duration, traffic sources): read the numbers in it. For Shorts, the share of people who stayed
instead of swiping away, and how much of the video they watched, explain views better than anything else.
Likes per 1,000 views show how much people liked it.

Work out, from OUR numbers (not general advice), WHY the winners did well and what they have in common
(streamer, kind of moment, hook, first second, title style, length, framing, captions, music used or not and
its mood/genre, posting hour) and what went wrong with the flops. Turn it into rules we can repeat. Be concrete and
specific. Keep rules that are still working, drop ones the data contradicts. With little data, change little.
Set streamer weights (0.2-3.0; higher = clip them more). Suggest ONE experiment to test next week.
Reply with ONLY JSON:
{{"summary": "3-4 sentences for the owner", "works": ["..."], "flops": ["..."], "fixes": ["..."],
 "title_style": "...", "hook_style": "...", "best_length_s": [15, 40], "layout": "fill|blur|either",
 "music_style": "when music helps on our channel, which moods/genres, how loud (or: not enough data)",
 "best_hours": [12, 17, 21], "streamer_weights": {{"name": 1.0}}, "avoid": ["..."], "experiment": "..."}}"""
    return ask(prompt, folder)
