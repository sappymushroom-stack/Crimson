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

STYLE = """HOW SHORTS GET PUSHED (research, Dec 2026, plus our own channel's numbers; the playbook below overrides it):
- YouTube decides in the first 1-2 seconds: viewers who swipe away kill the Short. Most watch on MUTE, so the
  first frame and the on-screen text must stop the scroll by themselves. A 0.5s pause before anything happens
  raises swipes. Test: muted, would the first second alone make you stay?
- COLD OPEN: open on the most striking frame of the whole moment (the reaction peak, the object, the chaos),
  then rewind to the setup. Never build up to it.
- HOOK TEXT on screen from frame 0: max 6 words, concrete, names the VISIBLE thing or person + a twist or
  question it raises ("HE THOUGHT HE GOT SCAMMED 😭", "SHE MADE THIS FOR SPEED?!"). Never vague filler
  ("WAIT FOR IT", "HE DIDN'T SEE THIS COMING", "YOU WON'T BELIEVE"). It must be paid off inside the clip.
- ORIGINALITY (YouTube cut feed reach for re-uploaded clips on Oct 1 2026; captions and small edits don't count,
  storytelling and commentary do): every Short needs our own layer: the cold-open structure plus 1-3 short story
  cards in our own voice that add context or a take the footage doesn't say (the stakes, the backstory, the
  irony, a reaction): "HE PAID $20K FOR THIS SUIT", "PLOT TWIST: IT FLIES". Never repeat the captions.
- Something changes every 2-4 seconds: a cut, a punch-in zoom on a reaction, a story card, a caption pop.
- 14-35s is our sweet spot (our 3 hits were 13.5-35s; everything over 40s flopped). One moment, payoff inside,
  end ON the payoff line (no trailing laughter or dead air) so it loops.
- What wins on our channel: a visible surprise and a big, real reaction to it (you can see the object or person
  causing it). What flops: reflective talking with nothing to look at, staged skits, P&L talk, menus, waiting.
- Titles: [Streamer] + one concrete thing + an emotion emoji ("Kai Cenat Found Out His Iron Man Suit Can FLY 😭").
  No clickbait the clip doesn't pay off.
- Avoid clips where copyrighted music is playing in the stream (Content ID), slurs, gambling/casino segments,
  anything sexual, or mocking a private person (bystanders, kids)."""


class ClaudeDown(RuntimeError):
    """Claude itself can't answer (signed out, usage limit, no internet): not the stream's fault."""


_down = {"now": False}


def check_claude(folder):
    """After a ClaudeDown, ask something tiny before any more big downloads. Raises while it's still down."""
    if _down["now"]:
        ask('Reply with ONLY this JSON: {"ok": true}', folder, timeout=120)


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
        _down["now"] = True
        raise ClaudeDown(text[:300])
    _down["now"] = False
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

Favor a visible surprise with a big real reaction, something that changes on screen. Pass on talking with
nothing to look at. Pick up to {n} moments that would make strong Shorts. Rate each 1-10 honestly for how viral it could go; only
keep 6+. For each, give rough start/end seconds in the stream (a bit wider than the clip, it gets trimmed later).
Note if it matches a trend above. If none are good, return an empty list.
Reply with ONLY JSON:
{{"moments": [{{"window": 1, "start": 0, "end": 0, "score": 7, "what": "one line of what happens", "trend": ""}}]}}"""
    return ask(prompt, folder).get("moments", [])


def _music_rules():
    if not store.settings().get("library_music"):
        return ("- music: always \"use\": false. The owner doesn't want royalty-free tracks (whatever the playbook says), so the\n"
                "  stream's own sound carries the clip: pick a cut whose first second sounds strong (a yell, a line, a crash).")
    return f"""- music: copyright-free background music from YouTube's Audio Library, mixed UNDER the stream audio (it ducks
  when people talk). Use it only when it makes the clip land harder for this audience: emotional or wholesome
  moments (Sad / Inspirational / Romantic), hype or chaos (Funky / Bright / Angry / Dark), suspense (Dramatic),
  long quiet stretches. Skip it when the stream audio is already non-stop loud, when music is already playing
  in the stream, or when it would undercut a joke's timing. Match the meaning and emotion of the moment.
  mood: one of {", ".join(MOODS)}. genre: one of {", ".join(GENRES)} (Hip Hop & Rap and Dance & Electronic
  suit most streamer clips; Cinematic for emotional ones). volume: "low" (talking-heavy), "medium", "high"
  (few words). If the playbook above says what music works on our channel, follow it."""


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
Then read {', '.join(clip.get('strips') or [])}: one small frame per second of all of it. Look there for the single most
striking instant (mid-air, the impact, the reveal, the peak face): that's the tease, and the cut must include it.
Speech: {words}
{clip.get('visible', '')}
Plan the Short:
- start/end (seconds in this footage): the main cut. Start right on the action (no dead air), end ON the payoff
  line. 12-38s.
- tease: [start, end] of 0.8-1.8s taken from the PAYOFF (the peak reaction / the most striking frame), shown
  FIRST as a cold open before the main cut, or null if the main cut's first second is already the peak.
- tease_shows: "him" if the tease works because of his face/reaction, "thing" if it's a stunt, object or event you can SEE
  in the frames (a flip mid-air, a blast, a crash, a reveal).
- story: 1-3 story cards in our own voice, max 7 words each, UPPERCASE ok, at seconds into the FINISHED Short
  (the tease plays first, then the main cut from its start). Context, stakes or a take the footage doesn't
  say; never a repeat of the captions; none in the first 2.5s (the hook is there).
- punch: up to 4 moments (seconds into the FINISHED Short) for a quick punch-in zoom: reactions, punchlines.
- layout: "fill" crops the 16:9 stream to fill the phone screen (best when one person/face is the focus);
  "blur" shows the whole 16:9 frame across the middle on a blurred copy (best when the whole frame matters,
  e.g. two people far apart, gameplay, a facecam in a corner).
  Prefer "fill": it follows the streamer by itself. "blur" makes everything small on a phone, so use it only when
  the clip makes no sense without the whole frame.
- focus: for "fill", where the action is across the frame, 0.0 = left edge, 0.5 = center, 1.0 = right edge.
  (The editor tracks the streamer's face itself and switches to facecam-over-gameplay when it sees one;
  focus is only the fallback when no face is found.)
- show: with "fill" the crop is only a third of the picture wide and stays on the streamer. Where a thing matters more
  than his face for a moment (the gift, the shadow on the wall, the ball going in) and it sits away from him, list
  [start, end, x]: seconds in THIS footage, x = the thing's middle across the frame, 0.0-1.0. At least 1.2s each, at
  most 3, only for things you can see in the frames; [] when his face is the point.
- hook: on-screen text from frame 0 to about 2.8s, max 6 words, following the hook rules above. Required.
  On-screen text (hook, story cards) can't show emoji; put emoji in the title only. The hook must not just
  repeat what he says in the first seconds (the captions show that): add what the footage doesn't say.
- captions: true to burn in word-by-word captions (almost always true when people talk).
{_music_rules()}
- title: the YouTube title, under 70 characters, names {streamer}. description: 1-2 lines. tags: 5-10.
- score: 1-10, how well you think it will do next to our other clips. The owner posts 3 Shorts every day, so the
  score only decides the order. Set "keep": false ONLY when the clip can't be posted: it breaks a content rule and no cut
  avoids it, or nothing you can see pays off. Low expected views, a mild reaction, which streamer it is, or not fitting
  the experiment are reasons for a lower score, never for "keep": false.
Reply with ONLY JSON:
{{"keep": true, "start": 0.0, "end": 30.0, "tease": [31.0, 32.4], "tease_shows": "him", "story": [{{"at": 6.0, "text": ""}}],
 "punch": [12.5], "layout": "fill", "focus": 0.5, "show": [], "hook": "", "captions": true,
 "music": {{"use": false, "mood": "", "genre": "", "volume": "low", "why": ""}},
 "title": "", "description": "", "tags": [], "score": 7, "why": "one sentence"}}"""
    return ask(prompt, folder)


def qa_short(streamer, sheet, plan, folder, strips=()):
    """Look at the FINISHED Short before it can post: would it stop the scroll, does it pay off, anything broken?"""
    prompt = f"""You're the last check before a YouTube Short from a {streamer} stream goes out. Be strict: a weak
Short hurts the whole channel's reach. Read {sheet.name}: frames of the FINISHED video, each labeled with its
time (the first row is the first 1.5 seconds, frame by frame). Then read {', '.join(strips)}: small frames, one per
second of the whole video. Look for the promised moment there before you say it's missing.

Planned hook: "{plan.get('hook', '')}". Title: "{plan.get('title', '')}". What happens: {plan.get('why', '')}

{STYLE}

Judge it like a viewer scrolling on mute:
- first_second (1-10): would the first second alone stop the scroll? Is something striking on screen at once?
- hook (1-10): is the text readable, short, concrete, about what's on screen, and paid off?
- payoff (1-10): does the clip deliver what the hook promises, and end on it?
- broken: anything wrong on screen (face cut off, black bars, text over the face, unreadable text, empty frame)?
If a better hook would fix it, write it (max 6 words). pass = true only if the first second and hook are both 7+
and nothing is broken.
Reply with ONLY JSON:
{{"pass": true, "first_second": 7, "hook": 7, "payoff": 7, "broken": "", "better_hook": "", "why": "one sentence"}}"""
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
POSTING TIME IS FIXED: the owner chose to post every day at 5:30 AM and keeps it that way. Don't suggest
moving it or experiments about it; compare new 5:30 AM posts with other 5:30 AM posts, and find what makes a
clip win at that hour (the clip itself: moment, hook, first second, story cards, length, music).
THREE SHORTS A DAY IS FIXED TOO: they go up together at 5:30 AM, from every streamer on the list. Don't suggest fewer
posts, one a day, or leaving a streamer out (use a low weight), and the experiment has to work inside those three.
{"" if store.settings().get("library_music") else "BACKGROUND MUSIC IS OFF: the owner doesn't want royalty-free tracks. Don't recommend adding them or test them."}
Set streamer weights (0.2-3.0; higher = clip them more). Suggest ONE experiment to test next week.
Reply with ONLY JSON:
{{"summary": "3-4 sentences for the owner", "works": ["..."], "flops": ["..."], "fixes": ["..."],
 "title_style": "...", "hook_style": "...", "best_length_s": [15, 40], "layout": "fill|blur|either",
 "music_style": "when music helps on our channel, which moods/genres, how loud (or: not enough data)",
 "best_hours": [12, 17, 21], "streamer_weights": {{"name": 1.0}}, "avoid": ["..."], "experiment": "..."}}"""
    return ask(prompt, folder)
