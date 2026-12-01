"""The editing room: ffmpeg (bundled by imageio-ffmpeg) and Whisper.

render() makes a Reel-ready file: 1080x1920, 30 fps, H.264 + AAC, loudness at -14 LUFS.
Vertical videos are cropped to fill; horizontal ones sit on a blurred copy of themselves.
iPhone HDR is tone-mapped so it doesn't look washed out. The hook and word captions are burned in with libass.
"""
import re
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from crimson import config

FONT_DIR = "/System/Library/Fonts/Supplemental"
FONT = "Arial Black"
W, H = 1080, 1920


def ffmpeg():
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def run(args, cwd=None, timeout=900):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-y"] + args, capture_output=True, text=True,
                       cwd=cwd, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError("ffmpeg failed: " + r.stderr.strip().splitlines()[-1][:300] if r.stderr else "ffmpeg failed")
    return r


def probe(path):
    r = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path)], capture_output=True, text=True)
    err = r.stderr
    m = re.search(r"Duration: (\d+):(\d+):([\d.]+)", err)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0.0
    video = next((ln for ln in err.splitlines() if "Video:" in ln), "")
    return {"duration": dur, "audio": "Audio:" in err,
            "hdr": any(k in video for k in ("arib-std-b67", "smpte2084", "bt2020"))}


def _font(size):
    for p in (f"{FONT_DIR}/Arial Bold.ttf", "/System/Library/Fonts/Helvetica.ttc"):
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            pass
    return ImageFont.load_default()


def _label(img, text, size=28):
    d = ImageDraw.Draw(img)
    f = _font(size)
    box = d.textbbox((0, 0), text, font=f)
    d.rectangle((0, 0, box[2] + 16, box[3] + 12), fill=(0, 0, 0))
    d.text((8, 4), text, fill=(255, 255, 255), font=f)


def grid(images, labels, out, cell_h=360, cols=4):
    tiles = []
    for img, lab in zip(images, labels):
        img = img.convert("RGB")
        img.thumbnail((cell_h * 2, cell_h))
        _label(img, lab)
        tiles.append(img)
    cell_w = max(t.width for t in tiles)
    rows = (len(tiles) + cols - 1) // cols
    sheet = Image.new("RGB", (cell_w * cols, cell_h * rows), (20, 20, 20))
    for i, t in enumerate(tiles):
        sheet.paste(t, ((i % cols) * cell_w, (i // cols) * cell_h))
    sheet.save(out, quality=85)
    return out


def thumb_sheet(candidates, out):
    imgs = []
    for c in candidates:
        try:
            imgs.append(Image.open(c["thumb"]))
        except OSError:
            imgs.append(Image.new("RGB", (320, 320)))
    return grid(imgs, [f"#{i + 1}" for i in range(len(candidates))], out, cell_h=300)


def frame_sheet(path, duration, out, n=8):
    """n frames spread through the video, labeled with their time."""
    work = Path(out).parent
    imgs, labels = [], []
    for i in range(n):
        t = duration * (i + 0.5) / n
        f = work / f"_frame{i}.jpg"
        run(["-ss", f"{t:.2f}", "-i", str(path), "-frames:v", "1", "-vf", "scale=-2:360", str(f)])
        imgs.append(Image.open(f))
        labels.append(f"{t:.1f}s")
    grid(imgs, labels, out)
    for f in work.glob("_frame*.jpg"):
        f.unlink()
    return out


_whisper = {}


def transcribe(path):
    """Speech with word timings: [{'start','end','text','words':[(start,end,word)]}]. Empty if nobody talks."""
    from faster_whisper import WhisperModel
    name = config.get("WHISPER_MODEL", "base.en")
    if name not in _whisper:
        _whisper[name] = WhisperModel(name, device="cpu", compute_type="int8")
    if not probe(path)["audio"]:
        return []
    # Decode with our ffmpeg (16 kHz mono floats): faster-whisper's own decoder chokes on some iPhone files.
    import numpy as np
    pcm = subprocess.run([ffmpeg(), "-hide_banner", "-i", str(path), "-vn", "-ac", "1", "-ar", "16000",
                          "-f", "f32le", "-"], capture_output=True, timeout=600).stdout
    audio = np.frombuffer(pcm, dtype=np.float32)
    if audio.size < 16000:
        return []
    segs, _ = _whisper[name].transcribe(audio, word_timestamps=True, vad_filter=True)
    out = []
    for s in segs:
        if s.no_speech_prob > 0.6 or not s.text.strip():
            continue
        out.append({"start": float(s.start), "end": float(s.end), "text": s.text.strip(),
                    "words": [(float(w.start), float(w.end), w.word.strip()) for w in (s.words or [])]})
    return out


def _t(sec):
    sec = max(sec, 0)
    return f"{int(sec // 3600)}:{int(sec % 3600 // 60):02d}:{sec % 60:05.2f}"


def _esc(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def write_ass(path, hook, transcript, start, end, captions):
    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0", "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        # Hook: white on a dark box, top third, clear of Instagram's top bar.
        f"Style: Hook,{FONT},76,&H00FFFFFF,&H00FFFFFF,&H00000000,&HB0000000,0,0,0,0,100,100,0,0,3,18,0,8,90,90,330,1",
        # Captions: big white words with a black outline, above the caption/buttons area.
        f"Style: Cap,{FONT},84,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,7,2,2,90,90,560,1",
        "", "[Events]", "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    if hook:
        lines.append(f"Dialogue: 1,{_t(0)},{_t(min(2.8, end - start))},Hook,,0,0,0,,{_esc(hook)}")
    if captions:
        words = [(a - start, b - start, w) for s in transcript for a, b, w in s["words"] if a >= start and b <= end]
        chunk = []
        for i, w in enumerate(words):
            chunk.append(w)
            gap = words[i + 1][0] - w[1] if i + 1 < len(words) else 9
            if len(chunk) == 3 or gap > 0.6 or w[2][-1:] in ".?!,":
                # Hold each chunk until the next one starts (no flicker), but not over the hook.
                show_from = max(chunk[0][0], 2.8 if hook else 0)
                until = min(words[i + 1][0], chunk[-1][1] + 0.6) if i + 1 < len(words) else chunk[-1][1] + 0.4
                if until > show_from:
                    text = _esc(" ".join(c[2] for c in chunk)).upper()
                    lines.append(f"Dialogue: 0,{_t(show_from)},{_t(until)},Cap,,0,0,0,,{text}")
                chunk = []
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def render(src, out, start, end, hook="", transcript=(), captions=False):
    info = probe(src)
    start = max(0.0, min(start, info["duration"] - 1))
    end = min(max(end, start + 3), info["duration"], start + 90)
    work = Path(out).parent
    subs = work / (Path(out).stem + ".ass")
    write_ass(subs, hook, transcript, start, end, captions)
    # Is it vertical? Look at a real frame (phones store rotation as metadata).
    probe_jpg = work / "_probe.jpg"
    run(["-ss", f"{start:.2f}", "-i", str(src), "-frames:v", "1", str(probe_jpg)])
    w, h = Image.open(probe_jpg).size
    probe_jpg.unlink()

    tone = ("zscale=t=linear:npl=100,format=gbrpf32le,zscale=p=bt709,tonemap=hable:desat=0,"
            "zscale=t=bt709:m=bt709:r=tv,format=yuv420p," if info["hdr"] else "")
    fill = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}"
    if h / w >= 1.5:
        video = f"[0:v]{tone}{fill},setsar=1,fps=30[base]"
    else:  # horizontal or square: blurred background, sharp video across the middle
        video = (f"[0:v]{tone}split[a][b];[a]{fill},boxblur=24:2[bg];[b]scale={W}:-2[fg];"
                 f"[bg][fg]overlay=(W-w)/2:(H-h)/2,setsar=1,fps=30[base]")
    graph = video + (f";[base]ass={subs.name}:fontsdir={FONT_DIR},"
                     "scale=out_range=tv:out_color_matrix=bt709,format=yuv420p[v]")
    args = ["-ss", f"{start:.2f}", "-t", f"{end - start:.2f}", "-i", str(src)]
    if info["audio"]:
        graph += ";[0:a]loudnorm=I=-14:TP=-1.5:LRA=11,aresample=48000[a]"
    else:  # Instagram is happier with an audio track, even a silent one
        args += ["-f", "lavfi", "-t", f"{end - start:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
        graph += ";[1:a]anull[a]"
    args += ["-filter_complex", graph, "-map", "[v]", "-map", "[a]",
             "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-profile:v", "high", "-pix_fmt", "yuv420p",
             "-color_range", "tv", "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
             "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-shortest", "-movflags", "+faststart", str(out)]
    run(args, cwd=str(work))
    return {"start": start, "end": end, "seconds": round(end - start, 1)}
