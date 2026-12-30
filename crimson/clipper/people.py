"""Who the camera should follow. faces.py only knows "a face"; this knows the streamer, even with his back turned.

scan(src, dur)      every person in the footage, 5 times a second (Apple Vision, on this Mac): box, face, clothes.
pick(scan, ...)     Claude sees 9 frames with numbered people and says which ones are the streamer (clothes, not
                    face recognition); those become the reference looks.
Track(scan, refs)   the streamer's position through the whole clip. The crop path knows what comes next, so it
                    moves with a camera swing instead of after it.
                    .clear(a, b): share of a stretch where his face is in the shot, not cut off and not blurred.
"""
import shutil
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

RATE = 5         # looks per second
FPS = 30
W, H = 640, 360


def _vision(jpg):
    """(bodies, faces) in one image as (left, top, right, bottom), 0..1 from the top left."""
    import Vision
    from Foundation import NSURL
    body = Vision.VNDetectHumanRectanglesRequest.alloc().init()
    body.setUpperBodyOnly_(True)
    face = Vision.VNDetectFaceRectanglesRequest.alloc().init()
    handler = Vision.VNImageRequestHandler.alloc().initWithURL_options_(NSURL.fileURLWithPath_(str(jpg)), None)
    ok, _ = handler.performRequests_error_([body, face], None)
    if not ok:
        return [], []

    def boxes(req):
        out = []
        for r in req.results() or []:
            if r.confidence() >= 0.4:
                b = r.boundingBox()
                out.append((b.origin.x, 1 - b.origin.y - b.size.height, b.origin.x + b.size.width, 1 - b.origin.y))
        return out
    return boxes(body), boxes(face)


def _look(hsv, box):
    """Colour fingerprint of the clothes: a hue/saturation/brightness histogram of the torso."""
    l, t, r, b = box
    h, w = hsv.shape[:2]
    x0, x1 = int(max(l + (r - l) * 0.2, 0) * w), int(min(r - (r - l) * 0.2, 1) * w)
    y0, y1 = int(max(t + (b - t) * 0.45, 0) * h), int(min(b, 1) * h)
    px = hsv[y0:y1, x0:x1].reshape(-1, 3).astype(int)
    if len(px) < 40:
        return None
    hue, sat, val = px[:, 0] * 12 // 256, np.digitize(px[:, 1], (60, 140)), px[:, 2] * 5 // 256
    hue = np.where(sat == 0, 0, hue)       # greys have no real hue
    hist = np.bincount(hue * 15 + sat * 5 + val, minlength=180).astype(float)
    return np.sqrt(hist / hist.sum())


def _people(jpg):
    img = Image.open(jpg).convert("RGB")
    hsv, grey = np.asarray(img.convert("HSV")), np.asarray(img.convert("L")).astype(float)
    bodies, faces = _vision(jpg)
    out, used = [], set()
    for b in bodies:
        mine = [(i, f) for i, f in enumerate(faces) if i not in used
                and b[0] - 0.02 < (f[0] + f[2]) / 2 < b[2] + 0.02 and f[1] < b[1] + (b[3] - b[1]) * 0.6
                and f[3] > b[1] - 0.03]
        face = min(mine, key=lambda m: abs(m[1][1] - b[1])) if mine else None
        if face:
            used.add(face[0])
        out.append((b, face and face[1]))
    for i, f in enumerate(faces):          # a face with no body found: guess the torso under it
        if i not in used:
            w, h = f[2] - f[0], f[3] - f[1]
            out.append(((f[0] - w, f[1] - h * 0.4, f[2] + w, min(f[3] + h * 2.2, 1.0)), f))
    sharp = float(np.abs(np.diff(grey, axis=1)).mean() + np.abs(np.diff(grey, axis=0)).mean())
    ppl = []
    for box, face in out:
        look = _look(hsv, box)
        if look is not None:
            ppl.append({"box": box, "face": face, "look": look,
                        "x": (face[0] + face[2]) * 0.3 + (box[0] + box[2]) * 0.2 if face else (box[0] + box[2]) / 2})
    return {"people": ppl, "sharp": sharp}


def scan(src, dur, ffmpeg):
    """[{t, people, sharp, jpg}] for the footage. The frames stay in `tmp` until close()."""
    tmp = Path(tempfile.mkdtemp(prefix="crimson-people-"))
    subprocess.run([ffmpeg, "-hide_banner", "-loglevel", "error", "-t", f"{dur:.2f}", "-i", str(src), "-vf",
                    f"fps={RATE},scale={W}:{H}:force_original_aspect_ratio=decrease,pad={W}:{H}:(ow-iw)/2:(oh-ih)/2",
                    "-q:v", "3", str(tmp / "%05d.jpg")], check=True, timeout=300)
    return {"tmp": tmp, "frames": [{"t": (i + 0.5) / RATE, "jpg": p, **_people(p)}
                                   for i, p in enumerate(sorted(tmp.glob("*.jpg")))]}


def close(found):
    shutil.rmtree(found["tmp"], ignore_errors=True)


def pick(found, streamer, what, ask, folder, name="who.jpg", n=9):
    """The streamer's reference looks, from Claude naming the numbered boxes. [] if he can't be told apart."""
    fr = found["frames"]
    busy = []
    for k in range(n):       # from each ninth of the clip, the frame with the most (and sharpest) people
        part = fr[len(fr) * k // n:len(fr) * (k + 1) // n]
        part = [f for f in part if f["people"]]
        if part:
            busy.append(max(part, key=lambda f: (min(len(f["people"]), 3), f["sharp"])))
    if not busy:
        return []
    font, sheet, boxes = ImageFont.load_default(26), Image.new("RGB", (W * 3, H * 3)), []
    for k, f in enumerate(busy):
        img = Image.open(f["jpg"]).convert("RGB")
        d = ImageDraw.Draw(img)
        for p in sorted(f["people"], key=lambda p: p["box"][0]):
            boxes.append(p)
            l, t, r, b = p["box"]
            d.rectangle((l * W, t * H, r * W, b * H), outline=(0, 255, 0), width=2)
            d.text((max(l * W, 0) + 4, max(t * H, 0) + 2), str(len(boxes)), font=font, fill=(255, 255, 0),
                   stroke_width=3, stroke_fill=(0, 0, 0))
        sheet.paste(img, ((k % 3) * W, (k // 3) * H))
    sheet.save(Path(folder) / name, quality=88)
    got = ask(f"""Read {name}: 9 or fewer frames in order from one clip of {streamer}'s own livestream. Every person found has a
numbered box. The crop of our vertical video has to follow the streamer: the person this stream is about, whom the
camera keeps coming back to, in the same clothes from frame to frame. The clip: {what}
Which numbers are him? Go by the clothes and the role in the scene; include the boxes where his back is turned.
Leave out other people, cutouts, posters, puppets and boxes you aren't sure of. Empty list if you can't tell.
Reply with ONLY JSON: {{"streamer": [1, 4], "wears": "a few words"}}""", folder)
    ids = [int(i) for i in got.get("streamer") or [] if str(i).isdigit() and 1 <= int(i) <= len(boxes)]
    return [boxes[i - 1]["look"] for i in ids]


class Track:
    """The streamer through the clip: one spot (or None) per sample."""
    NONE = 0.42      # the cost of saying "he isn't in this frame"

    def __init__(self, found, refs):
        self.frames, self.refs = found["frames"], np.array(refs)
        self.show = []       # [(start, end, x)]: stretches where the crop looks at a thing instead (set from the plan)
        self.who = self._follow()
        self.median_sharp = float(np.median([f["sharp"] for f in self.frames])) if self.frames else 0

    def _follow(self):
        """Cheapest path through everyone seen: looks like him, and doesn't teleport between looks."""
        prev, back = [(0.0, None)], []
        for f in self.frames:
            cur, links = [], []
            for p in f["people"] + [None]:
                own = self.NONE if p is None else 1 - float((self.refs @ p["look"]).max())
                costs = [c + (0.03 if (p is None) != (q is None) else 0 if p is None
                              else min(abs(p["x"] - q["x"]) * 1.2, 0.35)) for c, q in prev]
                j = int(np.argmin(costs))
                cur.append((costs[j] + own, p))
                links.append(j)
            back.append((cur, links))
            prev = cur
        out, j = [], int(np.argmin([c for c, _ in prev]))
        for cur, links in reversed(back):
            out.append(cur[j][1])
            j = links[j]
        return out[::-1]

    def _span(self, a, b):
        return [i for i, f in enumerate(self.frames) if a <= f["t"] < b]

    def seen(self, a, b):
        idx = self._span(a, b)
        return sum(self.who[i] is not None for i in idx) / max(len(idx), 1)

    def is_clear(self, i):
        p = self.who[i]
        return bool(p and p["face"] and p["face"][1] > 0.02 and p["face"][3] < 0.99 and p["face"][0] > 0.005
                    and p["face"][2] < 0.995 and self.frames[i]["sharp"] > self.median_sharp * 0.55)

    def clear(self, a, b):
        idx = self._span(a, b)
        return sum(self.is_clear(i) for i in idx) / max(len(idx), 1)

    def clear_ranges(self, least=0.8):
        """'3.0-7.4, 12.0-15.2': where his face is properly in the shot, for the planner."""
        ok = [self.is_clear(i) for i in range(len(self.frames))]
        ok = [o or (0 < i < len(ok) - 1 and ok[i - 1] and ok[i + 1]) for i, o in enumerate(ok)]
        out, start = [], None
        for i, o in enumerate(ok + [False]):
            if o and start is None:
                start = i
            elif not o and start is not None:
                if (i - start) / RATE >= least:
                    out.append((round(start / RATE, 1), round(i / RATE, 1)))
                start = None
        return out

    def path(self, a, dur, win):
        """Per-frame crop centers for [a, a+dur): as still as possible while he stays well inside the crop."""
        idx = self._span(a, a + dur)
        pts = [(self.frames[i]["t"] - a, self.who[i]["x"]) for i in idx if self.who[i]]
        if not pts:
            return None
        ts, xs = np.array(pts).T
        if len(xs) >= 5:      # kill one-look blips
            pad = np.pad(xs, 2, mode="edge")
            xs = np.median(np.stack([pad[k:k + len(xs)] for k in range(5)]), axis=0)
        t = np.arange(int(dur * FPS) + 1) / FPS
        want = np.interp(t, ts, xs)
        for s, e, x in self.show:
            want[(t + a >= s) & (t + a < e)] = x
        room = win * 0.11      # how far off center he may drift before the crop moves
        cam, r = want.copy(), 12
        kernel = np.hanning(2 * r + 3)[1:-1]
        kernel /= kernel.sum()
        for _ in range(60):    # pull the path tight inside that room: still when he's still, early when he moves
            cam = np.convolve(np.pad(cam, r, mode="edge"), kernel, mode="valid")
            cam = np.clip(cam, want - room, want + room)
        small = np.hanning(9)[1:-1] / np.hanning(9)[1:-1].sum()
        cam = np.convolve(np.pad(cam, 3, mode="edge"), small, mode="valid")
        return np.clip(cam, win / 2, 1 - win / 2).tolist()

    def heads(self, a, b):
        """(top, bottom) of his head, hair included, in each look between a and b: on-screen text stays off these."""
        out = []
        for i in self._span(a, b):
            p = self.who[i]
            if p and p["face"]:
                h = p["face"][3] - p["face"][1]
                out.append((p["face"][1] - h * 0.6, p["face"][3] + h * 0.15))
            elif p:
                l, t, r, btm = p["box"]
                out.append((t, t + min((btm - t) * 0.45, (r - l) * 1.6)))
        return out

    def best_near(self, a, b, reach, lo, hi):
        """The same length of clip near [a, b] with the clearest view of him: (a, b, share clear)."""
        n, best = b - a, (a, b, self.clear(a, b))
        for k in range(1, int(reach * RATE) + 1):
            for s in (a - k / RATE, a + k / RATE):
                if s >= lo and s + n <= hi and self.clear(s, s + n) > best[2] + 0.15:
                    best = (round(s, 2), round(s + n, 2), self.clear(s, s + n))
        return best
