"""The editing room for clips: ffmpeg (bundled) + Whisper, borrowed from the Reels bot's editor.

render_short(): 1080x1920 Short. faces.py looks for the streamer first: a big face is followed by a moving
  crop ("track"), a facecam over gameplay becomes facecam-on-top / game-below ("split"). Otherwise Claude's
  layout stands: "fill" crops at a fixed spot, "blur" keeps the whole frame on a blurred copy of itself. Hook at the top, the streamer's name, and clip-channel captions: 3 words at a time,
  the word being said pops in yellow.
render_long(): 1920x1080 compilation, each moment with a label and smaller captions, joined end to end.
thumbnail(): 1280x720 frame with big outlined text.
"""
import re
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


def _framing(src, start, dur, layout, W, H, work, stem):
    """Pick the crop from where the face is. Returns (layout actually used, ffmpeg video chain or None)."""
    if layout not in ("fill", "blur"):
        return layout, None
    try:
        sw, sh = _size(src)
        fr = faces.frame(src, start, dur, sw, sh, W, H, ffmpeg())
    except Exception as e:
        store.log("face_tracking_failed", error=str(e)[:200])
        return layout, None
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


def render_short(src, out, start, end, layout="fill", focus=0.5, hook="", transcript=(), captions=True,
                 streamer="", music=None):
    W, H = 1080, 1920
    info = probe(src)
    start = max(0.0, min(start, info["duration"] - 3))
    end = min(max(end, start + 8), info["duration"], start + 59)
    dur = end - start
    work = Path(out).parent
    subs = work / (Path(out).stem + ".ass")
    lines = _header(W, H, [
        f"Style: Hook,{FONT},78,&H00FFFFFF,&H00FFFFFF,&H00000000,&HC0000000,0,0,0,0,100,100,0,0,3,20,0,8,80,80,300,1",
        f"Style: Cap,{FONT},86,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,0,0,1,8,3,2,70,70,470,1",
        f"Style: Name,{FONT},46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H90000000,0,0,0,0,100,100,1,0,1,4,2,8,60,60,190,1",
    ])
    if streamer:
        lines.append(f"Dialogue: 0,{_t(0)},{_t(dur)},Name,,0,0,0,,{_esc(streamer).upper()}")
    if hook:
        lines.append(f"Dialogue: 1,{_t(0)},{_t(min(2.6, dur))},Hook,,0,0,0,,{_esc(hook).upper()}")
    if captions:
        lines += _caption_lines(transcript, start, end, "Cap", not_before=2.6 if hook else 0.0)
    subs.write_text("\n".join(lines) + "\n", encoding="utf-8")

    used, video = _framing(src, start, dur, layout, W, H, work, Path(out).stem)
    if video:
        pass
    elif layout == "blur":
        fill = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
        video = (f"[0:v]split[a][b];[a]{fill},boxblur=28:2,eq=brightness=-0.08[bg];[b]scale={W}:-2[fg];"
                 f"[bg][fg]overlay=(W-w)/2:(H-h)/2-120")
    else:  # fill: scale to the full height, crop a phone-width slice around the action
        f = min(max(float(focus), 0.0), 1.0)
        video = f"[0:v]scale=-2:{H},crop={W}:{H}:(iw-{W})*{f:.3f}:0"
    graph = (video + f",setsar=1,fps=30[base];[base]ass={subs.name}:fontsdir={FONT_DIR},format=yuv420p[v]")
    args = ["-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", str(src)]
    if music and info["audio"]:
        music = {**music, "gain": _music_volume(src, start, dur, music)}
    run(args + _audio_and_encode(info["audio"], dur, graph, out, music=music), cwd=str(work))
    return {"start": start, "end": end, "seconds": round(dur, 1), "layout": used}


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


def transcribe_range(audio, start, end):
    """Whisper on start..end seconds of a (long) audio file; times are seconds into the stream."""
    import numpy as np
    from faster_whisper import WhisperModel  # same model cache as the Reels bot
    from crimson import config
    name = config.get("WHISPER_MODEL", "base.en")
    if name not in base._whisper:
        base._whisper[name] = WhisperModel(name, device="cpu", compute_type="int8")
    pcm = subprocess.run([ffmpeg(), "-hide_banner", "-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(audio),
                          "-vn", "-ac", "1", "-ar", "16000", "-f", "f32le", "-"], capture_output=True, timeout=600).stdout
    pcm = np.frombuffer(pcm, dtype=np.float32)
    if pcm.size < 16000:
        return []
    segs, _ = base._whisper[name].transcribe(pcm, word_timestamps=True, vad_filter=True)
    out = []
    for s in segs:
        if s.no_speech_prob > 0.7 or not s.text.strip():
            continue
        out.append({"start": start + float(s.start), "end": start + float(s.end), "text": s.text.strip(),
                    "words": [(start + float(w.start), start + float(w.end), w.word.strip()) for w in (s.words or [])]})
    return out
