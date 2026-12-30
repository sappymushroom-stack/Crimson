"""The editing room for clips: ffmpeg (bundled) + Whisper, borrowed from the Reels bot's editor.

render_short(): 1080x1920 Short. With a people.Track the crop follows the streamer himself ("track"). Without one,
  faces.py follows the biggest face. A facecam over gameplay becomes facecam-on-top / game-below ("split"). Otherwise
  Claude's layout stands: "fill" crops at a fixed spot, "blur" keeps the whole frame on a blurred copy of itself. Hook at the top, the streamer's name, and clip-channel captions: 3 words at a time,
  the word being said pops in yellow.
render_long(): 1920x1080 compilation, each moment with a label and smaller captions, joined end to end.
thumbnail(): 1280x720 frame with big outlined text.
"""
import re
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from crimson.clipper import faces, store
from crimson.reels import editor as base

ffmpeg, run, probe, frame_sheet, transcribe = base.ffmpeg, base.run, base.probe, base.frame_sheet, base.transcribe
FONT_DIR, FONT = base.FONT_DIR, base.FONT
_t, _esc = base._t, base._esc
YELLOW, WHITE = "&H0000F0FF&", "&H00FFFFFF&"   # ASS colors are &HBBGGRR


def _header(w, h, styles):
    return ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 0", "",
            "[V4+ Styles]",
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, "
            "Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding", *styles, "",
            "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text"]


def _caption_lines(transcript, start, end, style, not_before=0.0, per=3):
    """Word-by-word captions: chunks of up to `per` words; the current word is yellow and a little bigger."""
    words = [(a - start, b - start, w) for s in transcript for a, b, w in s.get("words", [])
             if a >= start - 0.05 and b <= end + 0.05 and w.strip()]
    chunks, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        gap = words[i + 1][0] - w[1] if i + 1 < len(words) else 9
        if len(cur) == per or gap > 0.5 or w[2][-1:] in ".?!,":
            chunks.append(cur)
            cur = []
    lines = []
    for ci, chunk in enumerate(chunks):
        nxt = chunks[ci + 1][0][0] if ci + 1 < len(chunks) else chunk[-1][1] + 0.5
        for wi, (a, b, _) in enumerate(chunk):
            on = max(a, not_before)
            off = chunk[wi + 1][0] if wi + 1 < len(chunk) else min(nxt, chunk[-1][1] + 0.6)
            if off <= on:
                continue
            text = " ".join((f"{{\\c{YELLOW}\\fscx112\\fscy112}}{_esc(t).upper()}{{\\c{WHITE}\\fscx100\\fscy100}}"
                             if k == wi else _esc(t).upper()) for k, (_, _, t) in enumerate(chunk))
            lines.append(f"Dialogue: 0,{_t(on)},{_t(off)},{style},,0,0,0,,{text}")
    return lines


MUSIC_UNDER_DB = {"low": 14, "medium": 10, "high": 6}   # music this far below the clip audio, then ducked under speech


def _lufs(path, start, dur, video=False):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", str(path), "-vn",
                        "-af", "ebur128", "-f", "null", "-"], capture_output=True, text=True, timeout=300)
    m = re.findall(r"I:\s+(-?[\d.]+) LUFS", r.stderr)
    return float(m[-1]) if m else None


def _music_volume(src, start, dur, music):
    """Gain for the music so it sits the chosen number of dB under this clip's own audio."""
    clip, track = _lufs(src, start, dur), _lufs(music["file"], float(music.get("start", 0)), dur)
    if clip is None or track is None or clip < -60 or track < -60:
        return 0.15
    gap = MUSIC_UNDER_DB.get(music.get("volume"), MUSIC_UNDER_DB["low"])
    return round(min(10 ** ((clip - gap - track) / 20), 1.0), 3)


def _audio_and_encode(src_has_audio, dur, graph, out, extra_inputs=(), music=None):
    """music: {"file", "gain", "start": seconds into the track} mixed under the clip audio."""
    args = list(extra_inputs)
    if src_has_audio and music:
        vol = music.get("gain", 0.15)
        args += ["-ss", f"{float(music.get('start', 0)):.2f}", "-i", str(music["file"])]
        graph += (f";[0:a]aresample=48000,asplit=2[voice][key];"
                  f"[1:a]aresample=48000,aformat=channel_layouts=stereo,atrim=0:{dur:.2f},volume={vol},"
                  f"afade=t=in:d=0.8,afade=t=out:st={max(dur - 1.5, 0):.2f}:d=1.5[m];"
                  f"[m][key]sidechaincompress=threshold=0.04:ratio=5:attack=15:release=350[duck];"
                  f"[voice][duck]amix=inputs=2:duration=first:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
    elif src_has_audio:
        graph += ";[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"
    else:
        args += ["-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
        graph += ";[1:a]anull[a]"
    return args + ["-filter_complex", graph, "-map", "[v]", "-map", "[a]",
                   "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-profile:v", "high", "-pix_fmt", "yuv420p",
                   "-r", "30", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-ac", "2", "-shortest",
                   "-movflags", "+faststart", str(out)]


def _size(src):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(src)], capture_output=True, text=True)
    video = next((ln for ln in r.stderr.splitlines() if "Video:" in ln), "")
    m = re.search(r"[, ](\d{2,5})x(\d{2,5})[, \[]", video)
    return (int(m[1]), int(m[2])) if m else (1920, 1080)


def _even(n):
    return max(2, int(round(n / 2)) * 2)


def _framing(src, start, dur, layout, W, H, work, stem, track=None):
    """Pick the crop from where the streamer is. Returns (layout actually used, ffmpeg video chain or None)."""
    if layout not in ("fill", "blur"):
        return layout, None
    try:
        sw, sh = _size(src)
        fr = faces.frame(src, start, dur, sw, sh, W, H, ffmpeg())
    except Exception as e:
        store.log("face_tracking_failed", error=str(e)[:200])
        return layout, None
    seen = track.seen(start, start + dur) if track else 0
    if seen >= 0.3 and (fr or {}).get("mode") != "split":     # we know who he is: follow him, not just any face
        win = W / H / (sw / sh)
        fr = {"mode": "track", "win": win, "centers": track.path(start, dur, win),
              "why": f"the streamer, seen {seen:.0%}, face clear {track.clear(start, start + dur):.0%}"}
    store.log("framing", clip=stem, asked=layout, found=(fr or {}).get("mode"), why=(fr or {}).get("why", ""))
    if fr and fr["mode"] == "split":
        x, y, w = fr["face"]
        top, bot = 700, H - 700
        bw = _even(min(w * sw * 3.4, sw * 0.45))
        bh = _even(bw * top / W)
        bx = min(max(x * sw - bw / 2, 0), sw - bw)
        by = min(max(y * sh - bh / 2 + bh * 0.12, 0), sh - bh)   # a little lower: keep the shoulders in
        gw = _even(min(sh * W / bot, sw))
        return "split", (f"[0:v]split[c][g];[c]crop={bw}:{bh}:{int(bx)}:{int(by)},scale={W}:{top}[cam];"
                         f"[g]crop={gw}:{sh}:{(sw - gw) // 2}:0,scale={W}:{bot}[game];[cam][game]vstack")
    if fr and fr["mode"] == "track" and layout == "fill":
        scaled_w = _even(sw * H / sh)
        cmd = work / f"{stem}.cam"
        x0 = faces.sendcmd_file(fr["centers"], fr["win"], scaled_w, W, cmd)
        return "track", f"[0:v]scale={scaled_w}:{H},sendcmd=f={cmd.name},crop@cam={W}:{H}:{x0}:0"
    return layout, None


PIECE_ENC = ["-c:v", "libx264", "-preset", "fast", "-crf", "14", "-pix_fmt", "yuv420p", "-r", "30",
             "-c:a", "aac", "-b:a", "256k", "-ar", "48000", "-ac", "2"]


def _frame_segment(src, a, b, layout, focus, out, has_audio, W=1080, H=1920, track=None):
    """One stretch of the source, framed for 9:16 (face tracking / facecam split / fill / blur), no text yet."""
    work = Path(out).parent
    used, video = _framing(src, a, b - a, layout, W, H, work, Path(out).stem, track)
    if not video:
        if layout == "blur":
            fill = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
            video = (f"[0:v]split[a][b];[a]{fill},boxblur=28:2,eq=brightness=-0.08[bg];[b]scale={W}:-2[fg];"
                     f"[bg][fg]overlay=(W-w)/2:(H-h)/2-120")
        else:  # fill: scale to the full height, crop a phone-width slice around the action
            f = min(max(float(focus), 0.0), 1.0)
            video = f"[0:v]scale=-2:{H},crop={W}:{H}:(iw-{W})*{f:.3f}:0"
    graph = video + ",setsar=1,fps=30,format=yuv420p[v]"
    args = ["-ss", f"{a:.2f}", "-t", f"{b - a:.2f}", "-i", str(src)]
    if has_audio:
        args += ["-filter_complex", graph, "-map", "[v]", "-map", "0:a"]
    else:
        args += ["-f", "lavfi", "-t", f"{b - a:.2f}", "-i", "anullsrc=r=48000:cl=stereo",
                 "-filter_complex", graph, "-map", "[v]", "-map", "1:a"]
    run(args + PIECE_ENC + ["-shortest", str(out)], cwd=str(work))
    return used


def _zoom_chain(punch, W=1080, H=1920, amount=0.12, hold=0.7):
    """Quick punch-in zooms (snap in, hold, snap out) toward the upper third, where the face sits."""
    if not punch:
        return ""
    z = "+".join(f"between(t,{p:.2f},{p + hold:.2f})" for p in punch)
    zf = f"(1+{amount}*({z}))"
    return (f",scale=w='2*trunc({W}*{zf}/2)':h='2*trunc({H}*{zf}/2)':eval=frame"
            f",crop={W}:{H}:(in_w-{W})/2:(in_h-{H})*0.35")


def render_short(src, out, start, end, layout="fill", focus=0.5, hook="", transcript=(), captions=True,
                 streamer="", music=None, tease=None, story=(), punch=(), track=None):
    """The Short: [cold-open tease] + main cut, then hook, story cards, captions, punch-ins and music on top."""
    W, H = 1080, 1920
    info = probe(src)
    start = max(0.0, min(start, info["duration"] - 3))
    end = min(max(end, start + 8), info["duration"], start + 59)
    dur = end - start
    work = Path(out).parent
    stem = Path(out).stem
    segs = []
    if tease and len(tease) == 2:
        ta, tb = max(0.0, float(tease[0])), min(float(tease[1]), info["duration"])
        if 0.5 <= tb - ta <= 2.2:
            segs.append((ta, tb))
    segs.append((start, end))

    pieces, used = [], layout
    for k, (a, b) in enumerate(segs):
        piece = work / f"{stem}.part{k}.mp4"
        u = _frame_segment(src, a, b, layout, focus, piece, info["audio"], W, H, track)
        used = u if (a, b) == (start, end) else used
        pieces.append(piece)
    joined = work / f"{stem}.joined.mp4"
    if len(pieces) > 1:
        join(pieces, joined)
    else:
        pieces[0].replace(joined)
    for pc in pieces:
        pc.unlink(missing_ok=True)
    offset = (segs[0][1] - segs[0][0]) if len(segs) > 1 else 0.0
    total = offset + dur

    subs = work / (stem + ".ass")
    lines = _header(W, H, [
        f"Style: Hook,{FONT},88,&H00FFFFFF,&H00FFFFFF,&H00000000,&HD0000000,0,0,0,0,100,100,0,0,3,22,0,8,70,70,300,1",
        f"Style: Story,{FONT},68,&H00000000,&H00000000,&H0000F0FF,&H0000F0FF,0,0,0,0,100,100,0,0,3,18,0,8,80,80,300,1",
        f"Style: Cap,{FONT},86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,8,3,2,70,70,470,1",
        f"Style: Name,{FONT},46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,4,2,8,60,60,190,1",
    ])

    def text_y(t0, t1, size, text):
        """How far down a card goes: the top if his head isn't there, otherwise the spot that covers him least."""
        if not track or used != "track":
            return 300
        heads = track.heads(start + max(t0 - offset, 0), start + t1 - offset) if t1 > offset else []
        if offset and t0 < offset:
            heads += track.heads(segs[0][0] + t0, segs[0][0] + min(t1, offset))
        tall = (1 + int(len(text) * size * 0.72 / (W - 150))) * size * 1.25 + 40

        def hidden(y):
            return sum(max(0, min(y + tall, b * H) - max(y - 20, a * H)) / max((b - a) * H, 1) for a, b in heads)
        spots = [300, 1000, 820, 640]
        best = min(hidden(y) for y in spots)
        return next(y for y in spots if hidden(y) <= best + 0.05 * len(heads))

    pop = "{\\fad(120,80)}"   # story cards fade in (scaling would re-wrap the lines)
    if streamer:
        lines.append(f"Dialogue: 0,{_t(0)},{_t(total)},Name,,0,0,0,,{_esc(streamer).upper()}")
    if hook:  # still and full size from frame 0: any scale animation re-wraps the lines and reads as flicker
        lines.append(f"Dialogue: 2,{_t(0)},{_t(min(2.8, total))},Hook,,0,0,"
                     f"{text_y(0, min(2.8, total), 88, _screen_text(hook))},,{_esc(_screen_text(hook)).upper()}")
    for card in story or []:
        try:
            at, text = max(2.8, float(card.get("at", 0))), _screen_text(card.get("text", ""))
        except (TypeError, ValueError, AttributeError):
            continue
        if text and at < total - 1:
            lines.append(f"Dialogue: 1,{_t(at)},{_t(min(at + 2.4, total))},Story,,0,0,"
                         f"{text_y(at, min(at + 2.4, total), 68, text)},,{pop}{_esc(text).upper()}")
    if captions:
        if offset:
            lines += [_shift(ln, 0) for ln in _caption_lines(transcript, segs[0][0], segs[0][1], "Cap")]
        lines += [_shift(ln, offset) for ln in _caption_lines(transcript, start, end, "Cap")]
    subs.write_text("\n".join(lines) + "\n", encoding="utf-8")

    flash = (f",drawbox=x=0:y=0:w=iw:h=ih:color=white@0.85:t=fill:enable='between(t,{offset:.2f},{offset + 0.07:.2f})'"
             if offset else "")
    graph = (f"[0:v]null{_zoom_chain([p for p in (punch or []) if 0 <= float(p) < total - 0.3], W, H)}{flash},"
             f"setsar=1[base];[base]ass={subs.name}:fontsdir={FONT_DIR},format=yuv420p[v]")
    if music and info["audio"]:
        music = {**music, "gain": _music_volume(joined, 0, total, music)}
    run(["-i", str(joined)] + _audio_and_encode(info["audio"], total, graph, out, music=music), cwd=str(work))
    joined.unlink(missing_ok=True)
    return {"start": start, "end": end, "seconds": round(total, 1), "layout": used,
            "tease": list(segs[0]) if offset else None}


_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]+")


def _screen_text(t):
    """On-screen text: the caption font has no emoji (they show as empty boxes), so drop them."""
    return re.sub(r"\s{2,}", " ", _EMOJI.sub("", str(t or ""))).strip()


def _shift(line, by):
    """Move one ASS Dialogue line later by `by` seconds."""
    if not by:
        return line
    head, rest = line.split(",", 1)
    a, b, tail = rest.split(",", 2)
    def sec(x):
        h, m, s2 = x.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s2)
    return f"{head},{_t(sec(a) + by)},{_t(sec(b) + by)},{tail}"


def render_piece(src, out, start, end, label="", transcript=(), streamer=""):
    """One moment of the long-form video, 1920x1080."""
    W, H = 1920, 1080
    info = probe(src)
    start = max(0.0, min(start, info["duration"] - 2))
    end = min(max(end, start + 4), info["duration"])
    dur = end - start
    work = Path(out).parent
    subs = work / (Path(out).stem + ".ass")
    lines = _header(W, H, [
        f"Style: Cap,{FONT},64,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,6,2,2,80,80,70,1",
        f"Style: Label,{FONT},54,&H00FFFFFF,&H00FFFFFF,&H00000000,&HC00000C0,0,0,0,0,100,100,0,0,3,16,0,7,50,50,50,1",
    ])
    if label:
        tag = f"{streamer.upper()}: {label.upper()}" if streamer else label.upper()
        lines.append(f"Dialogue: 1,{_t(0)},{_t(min(3.2, dur))},Label,,0,0,0,,{{\\fad(150,250)}}{_esc(tag)}")
    lines += _caption_lines(transcript, start, end, "Cap", per=4)
    subs.write_text("\n".join(lines) + "\n", encoding="utf-8")
    graph = (f"[0:v]scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2,setsar=1,"
             f"fps=30,fade=t=in:st=0:d=0.25,ass={subs.name}:fontsdir={FONT_DIR},format=yuv420p[v]")
    args = ["-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", str(src)]
    run(args + _audio_and_encode(info["audio"], dur, graph, out), cwd=str(work))
    return round(dur, 1)


def join(pieces, out):
    """Join pieces rendered with identical settings (no re-encode)."""
    lst = Path(out).with_suffix(".txt")
    lst.write_text("".join(f"file '{Path(p).resolve()}'\n" for p in pieces), encoding="utf-8")
    run(["-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", "-movflags", "+faststart", str(out)])
    lst.unlink()
    return out


def _font(size):
    for p in (f"{FONT_DIR}/Arial Black.ttf", f"{FONT_DIR}/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def thumbnail(src, at, text, out):
    """A 1280x720 thumbnail: a frame, slightly punched up, with big outlined text on the left."""
    frame = Path(out).with_suffix(".frame.jpg")
    run(["-ss", f"{max(at, 0):.2f}", "-i", str(src), "-frames:v", "1",
         "-vf", "scale=1280:720:force_original_aspect_ratio=increase,crop=1280:720,eq=contrast=1.12:saturation=1.3",
         str(frame)])
    img = Image.open(frame).convert("RGB")
    d = ImageDraw.Draw(img)
    words, lines, size = text.upper().split(), [], 120
    font = _font(size)
    for w in words:  # wrap to ~60% of the width
        if lines and d.textlength(lines[-1] + " " + w, font=font) < 760:
            lines[-1] += " " + w
        else:
            lines.append(w)
    y = 720 - 40 - len(lines) * (size + 10)
    for i, line in enumerate(lines):
        d.text((40, y + i * (size + 10)), line, font=font, fill=(255, 230, 0) if i == len(lines) - 1 else (255, 255, 255),
               stroke_width=10, stroke_fill=(0, 0, 0))
    img.save(out, quality=92)
    frame.unlink()
    return out


CAPTION_MODEL = "small.en"   # the clip's own captions: clearer than base.en, still ~20 s for a 1-minute clip


def transcribe_clip(path, streamer=""):
    """Captions for one downloaded moment, with the better model and the streamer's name as a spelling hint."""
    from crimson import config
    d = probe(path)
    if not d["audio"]:
        return []
    return transcribe_range(path, 0, d["duration"], model=config.get("CLIPPER_CAPTION_MODEL", CAPTION_MODEL),
                            hint=f"{streamer} stream, chat." if streamer else None)


def transcribe_range(audio, start, end, model=None, hint=None):
    """Whisper on start..end seconds of a (long) audio file; times are seconds into the stream."""
    import numpy as np
    from faster_whisper import WhisperModel  # same model cache as the Reels bot
    from crimson import config
    name = model or config.get("WHISPER_MODEL", "base.en")
    if name not in base._whisper:
        base._whisper[name] = WhisperModel(name, device="cpu", compute_type="int8")
    pcm = subprocess.run([ffmpeg(), "-hide_banner", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(audio),
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, timeout=600).stdout
    pcm = np.frombuffer(pcm, dtype=np.float32)
    if pcm.size < 16000:
        return []
    segs, _ = base._whisper[name].transcribe(pcm, word_timestamps=True, vad_filter=True, initial_prompt=hint)
    out = []
    for s in segs:
        if s.no_speech_prob > 0.7 or not s.text.strip():
            continue
        out.append({"start": start + float(s.start), "end": start + float(s.end), "text": s.text.strip(),
                    "words": [(start + float(w.start), start + float(w.end), w.word.strip()) for w in (s.words or [])]})
    return out


def strips(video, out, tile, cols, rows, every=1.0):
    """Small labeled frames of the whole video, one per `every` seconds, on as many sheets as it takes: quick moves
    (a flip, a catch) fall between the bigger, sparser frames."""
    out = Path(out)
    tmp = out.with_suffix(".frames")
    tmp.mkdir(exist_ok=True)
    try:
        run(["-i", str(video), "-vf", f"fps={1 / every},scale={tile[0]}:{tile[1]}", "-q:v", "4", str(tmp / "%04d.jpg")])
        shots, sheets = sorted(tmp.glob("*.jpg")), []
        for n in range(0, len(shots), cols * rows):
            part = shots[n:n + cols * rows]
            sheet = Image.new("RGB", (tile[0] * cols, tile[1] * -(-len(part) // cols)))
            for i, f in enumerate(part):
                img = Image.open(f).convert("RGB")
                ImageDraw.Draw(img).text((4, 2), f"{(n + i + 0.5) * every:.1f}s", font=_font(18), fill=(255, 255, 0),
                                         stroke_width=2, stroke_fill=(0, 0, 0))
                sheet.paste(img, ((i % cols) * tile[0], (i // cols) * tile[1]))
            path = out.with_name(f"{out.stem}{len(sheets) + 1}.jpg")
            sheet.save(path, quality=85)
            sheets.append(path)
        return sheets
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def qa_sheet(video, out, extra=()):
    """Frames of a finished Short for the last check: 0-1.5s frame by frame (row 1), then the rest (story cards
    included, via `extra` times) spread out, ending on the last frame."""
    d = probe(video)["duration"]
    rest = sorted({round(min(float(t), d - 0.4), 1) for t in extra if 1.6 < float(t) < d}
                  | {round(1.5 + (d - 1.8) * k / 6, 1) for k in range(1, 6)})
    while len(rest) > 5:  # keep 5: the extra times first, then the even spread
        spread = [t for t in rest if t not in {round(float(x), 1) for x in extra}]
        rest.remove(spread[len(spread) // 2] if spread else rest[-1])
    times = [0.0, 0.3, 0.6, 0.9, 1.2, 1.5] + rest + [max(d - 0.3, 0)]
    tiles = []
    for t in times:
        f = Path(out).with_suffix(f".{len(tiles)}.jpg")
        run(["-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1", "-vf", "scale=270:480", str(f)])
        img = Image.open(f).convert("RGB")
        ImageDraw.Draw(img).text((8, 8), f"{t:.1f}s", font=_font(26), fill=(255, 255, 0), stroke_width=3,
                                 stroke_fill=(0, 0, 0))
        tiles.append(img)
        f.unlink()
    sheet = Image.new("RGB", (270 * 6, 480 * 2), (0, 0, 0))
    for i, img in enumerate(tiles):
        sheet.paste(img, ((i % 6) * 270, (i // 6) * 480))
    sheet.save(out, quality=88)
    return Path(out)
