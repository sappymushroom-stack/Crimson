"""Face tracking for the 9:16 crop, using Apple's Vision framework (on-device, no model download).

frame(src, start, dur) samples the clip a few times a second, finds the streamer's face and decides:
  "track": the face is big in the shot (IRL streams): the crop follows it like a camera operator,
           holding still until the face drifts, then easing over.
  "split": a small face that never moves near a side (a facecam over gameplay): facecam on top, game below.
  None:    no steady face found; the editor keeps Claude's layout.
"""
import shutil
import statistics
import subprocess
import tempfile
from pathlib import Path

SAMPLES_PER_SEC = 4
FPS = 30


def _detect(jpg):
    """Faces in one image as (x_center, y_center, width, height), 0..1, y measured from the top."""
    import Vision
    from Foundation import NSURL
    req = Vision.VNDetectFaceRectanglesRequest.alloc().init()
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(str(jpg)), None)
    ok, _ = handler.performRequests_error_([req], None)
    if not ok:
        return []
    out = []
    for f in req.results() or []:
        if f.confidence() < 0.5:
            continue
        b = f.boundingBox()
        out.append((b.origin.x + b.size.width / 2, 1 - (b.origin.y + b.size.height / 2), b.size.width, b.size.height))
    return out


def _samples(src, start, dur, ffmpeg):
    """[(t, faces)] for the clip, t in seconds from the clip start."""
    tmp = Path(tempfile.mkdtemp(prefix="crimson-faces-"))
    try:
        subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}",
                        "-i", str(src), "-vf", f"fps={SAMPLES_PER_SEC},scale=640:-2", "-q:v", "4",
                        str(tmp / "%05d.jpg")], check=True, timeout=300)
        return [((i + 0.5) / SAMPLES_PER_SEC, _detect(p)) for i, p in enumerate(sorted(tmp.glob("*.jpg")))]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _star(f):
    """Who the camera is on: big AND near the middle (IRL camera operators keep the streamer centered;
    a big face at the edge is usually security or a passer-by)."""
    return f[2] * (1.2 - abs(f[0] - 0.5))


def _main_face(samples):
    """Follow one person: stick with the face nearest the last one, otherwise take the biggest."""
    picked, last = [], None
    for t, faces in samples:
        if not faces:
            picked.append((t, None))
            continue
        if last is not None:
            near = min(faces, key=lambda f: abs(f[0] - last[0]))
            face = near if abs(near[0] - last[0]) < 0.15 else max(faces, key=_star)
        else:
            face = max(faces, key=_star)
        picked.append((t, face))
        last = face
    return picked


def _path(picked, dur, win):
    """Per-frame crop centers (0..1 of the source width) for a calm, camera-operator-style follow."""
    xs = [f[0] if f else None for _, f in picked]
    first = next(x for x in xs if x is not None)   # fill gaps by holding the last known spot
    held, cur = [], first
    for x in xs:
        cur = x if x is not None else cur
        held.append(cur)
    smooth = [statistics.median(held[max(0, i - 2):i + 3]) for i in range(len(held))]   # kill one-frame blips
    lo, hi = win / 2, 1 - win / 2
    cam, out, n = min(max(smooth[0], lo), hi), [], int(dur * FPS) + 1
    moving = False
    for k in range(n):
        i = min(int(k / FPS * SAMPLES_PER_SEC), len(smooth) - 1)
        target = min(max(smooth[i], lo), hi)
        gap = target - cam
        if abs(gap) > win * 0.18:      # face is drifting toward the edge of the shot: start moving
            moving = True
        if moving:
            cam += gap * 0.10          # ease in, about a third of a second to settle
            if abs(gap) < win * 0.03:
                moving = False
        out.append(cam)
    return out


def frame(src, start, dur, src_w, src_h, out_w=1080, out_h=1920, ffmpeg="ffmpeg"):
    samples = _samples(src, start, dur, ffmpeg)
    if not samples:
        return None
    biggest = [max(f[2] for f in fs) for _, fs in samples if fs]
    if biggest:   # drop faces far smaller than the main one (a facecam in the corner, people in the background)
        floor = statistics.median(biggest) * 0.45
        samples = [(t, [f for f in fs if f[2] >= floor]) for t, fs in samples]
    win = (out_w / out_h) / (src_w / src_h)            # crop width as a share of the source width
    if dur < 2.5:   # a cold-open tease: too short to follow anyone; hold one still shot on everyone in it
        xs = [f[0] for _, fs in samples for f in fs]
        if not xs:
            return {"mode": None, "why": "no face in the tease"}
        lo, hi = min(xs), max(xs)
        cx = (lo + hi) / 2 if hi - lo < win * 0.8 else statistics.median(xs)
        cx = min(max(cx, win / 2), 1 - win / 2)
        return {"mode": "track", "centers": [cx] * (int(dur * FPS) + 1), "win": win,
                "why": f"still shot on {len(xs)} faces"}
    picked = _main_face(samples)
    seen = [f for _, f in picked if f]
    if len(seen) < 0.4 * len(picked):
        return {"mode": None, "why": f"face in {len(seen)}/{len(picked)} samples"}
    w = statistics.median(f[2] for f in seen)
    x = statistics.median(f[0] for f in seen)
    y = statistics.median(f[1] for f in seen)
    x_spread = statistics.pstdev(f[0] for f in seen)
    y_spread = statistics.pstdev(f[1] for f in seen)
    if w < 0.075 and x_spread < 0.02 and y_spread < 0.03 and (x < 0.3 or x > 0.7):
        return {"mode": "split", "face": (x, y, w), "why": f"facecam at x={x:.2f}, width {w:.2f}"}
    return {"mode": "track", "centers": _path(picked, dur, win), "win": win,
            "why": f"face in {len(seen)}/{len(picked)} samples, width {w:.2f}"}


def sendcmd_file(centers, win, scaled_w, out_w, path, name="crop@cam"):
    """ffmpeg sendcmd script that moves the crop each frame (only when the pixel value changes)."""
    lines, last = [], None
    for k, c in enumerate(centers):
        px = int(round(min(max(c - win / 2, 0), 1 - win) * scaled_w))
        px = min(max(px, 0), scaled_w - out_w)
        if px != last:
            lines.append(f"{k / FPS:.3f} {name} x {px};")
            last = px
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return lines[0].split()[-1].rstrip(";") if lines else "0"
