"""Find the good moments in long gameplay recordings -> work/scan/<stem>.json + frame sheets.

Per second we measure loudness (crashes, explosions, gunfire, sirens) and motion (frame difference).
Seconds that barely move or are near-black are marked dead (pause menu, map, loading screen); the
story background stage avoids them. The loudest/busiest moments become candidate meme clips, each
with a contact sheet of frames (work/scan/<stem>/m01_12m31s.jpg) to decide what's actually funny."""
import subprocess
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from storypipe.background import VIDEO_EXTS, collect, probe_duration
from storypipe.config import read_json, write_json

FPS = 2                # motion is sampled at 2 frames per second
SMALL = (64, 36)       # ...on tiny greyscale frames
DEAD_MOTION = 0.8      # mean abs pixel change (0-255) below this = static screen
DEAD_BRIGHT = 14       # mean brightness below this = black / fade
SHEET_W, SHEET_COLS = 480, 4
FONT = "/System/Library/Fonts/Supplemental/Arial Bold.ttf"


def scan_path(cfg, video):
    return cfg["work_dir"] / "scan" / f"{Path(video).stem}.json"


def load(cfg, video):
    """The scan for a footage file, or None if it hasn't been scanned (or changed since)."""
    p = scan_path(cfg, video)
    if not p.exists():
        return None
    data = read_json(p)
    return data if data.get("mtime") == Path(video).stat().st_mtime else None


def ffmpeg_raw(args):
    return subprocess.run(["ffmpeg", "-v", "error", *args, "-"], capture_output=True, check=True).stdout


def per_second(values, rate, n):
    values = np.asarray(values[: n * rate], dtype=np.float32)
    values = np.pad(values, (0, n * rate - len(values)), mode="edge" if len(values) else "constant")
    return values.reshape(n, rate).mean(axis=1)


def signals(video, duration):
    """Per-second motion, brightness and loudness (dB) arrays."""
    n = int(duration)
    w, h = SMALL
    raw = ffmpeg_raw(["-i", str(video), "-an", "-vf",
                      f"fps={FPS},scale={w}:{h},format=gray", "-f", "rawvideo"])
    frames = np.frombuffer(raw, np.uint8)[: len(raw) // (w * h) * w * h].reshape(-1, h, w).astype(np.float32)
    diff = np.concatenate([[0.0], np.abs(np.diff(frames, axis=0)).mean(axis=(1, 2))]) if len(frames) else []
    motion = per_second(diff, FPS, n)
    bright = per_second(frames.mean(axis=(1, 2)) if len(frames) else [], FPS, n)
    try:
        pcm = ffmpeg_raw(["-i", str(video), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le"])
        audio = np.frombuffer(pcm[: len(pcm) // 2 * 2], np.int16).astype(np.float32) / 32768
    except subprocess.CalledProcessError:  # no audio track
        audio = np.zeros(0, np.float32)
    audio = np.pad(audio[: n * 8000], (0, max(0, n * 8000 - len(audio))))
    rms = np.sqrt((audio.reshape(n, 8000) ** 2).mean(axis=1))
    loud = 20 * np.log10(rms + 1e-5)
    return motion, bright, loud


def robust_z(x):
    med = np.median(x)
    mad = np.median(np.abs(x - med)) * 1.4826 + 1e-6
    return (x - med) / mad


def score(motion, bright, loud):
    """Interest per second: loud, sudden-loud, and high-motion seconds score high; dead seconds 0."""
    dead = (motion < DEAD_MOTION) | (bright < DEAD_BRIGHT)
    prev = np.convolve(np.pad(loud, (3, 0), mode="edge"), np.ones(3) / 3, mode="valid")[: len(loud)]
    jump = loud - prev  # dB above the previous 3 seconds
    s = np.clip(robust_z(loud), 0, None) + 0.5 * np.clip(jump / 3, 0, None) + 0.5 * np.clip(robust_z(motion), 0, None)
    s = np.convolve(s, np.ones(3) / 3, mode="same")
    s[dead] = 0
    return s, dead


def pick_moments(s, top, pre, post, min_score=1.0):
    """Greedy peak picking: best second, window [peak-pre, peak+post], suppress overlaps, repeat."""
    s = s.copy()
    moments = []
    while len(moments) < top and len(s) and s.max() >= min_score:
        peak = int(s.argmax())
        start, end = max(0, peak - pre), min(len(s), peak + post)
        moments.append({"peak": peak, "start": start, "end": end, "score": round(float(s[peak]), 2)})
        s[max(0, peak - pre - post): peak + pre + post] = 0
    return sorted(moments, key=lambda m: m["start"])


def stamp(t):
    t = int(t)
    return f"{t // 3600}h{t // 60 % 60:02d}m{t % 60:02d}s" if t >= 3600 else f"{t // 60}m{t % 60:02d}s"


def frame_at(video, t, width=SHEET_W):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                          "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "png", "-"],
                         capture_output=True, check=True).stdout
    return Image.open(BytesIO(raw)).convert("RGB")


def contact_sheet(video, start, end, dest, n=8):
    """n frames evenly across [start, end], timestamped, in a 4-wide grid."""
    times = [start + (end - start) * i / max(1, n - 1) for i in range(n)]
    frames = [frame_at(video, min(t, end - 0.05)) for t in times]
    fw, fh = frames[0].size
    rows = (n + SHEET_COLS - 1) // SHEET_COLS
    sheet = Image.new("RGB", (fw * SHEET_COLS, fh * rows), "black")
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(FONT, 28)
    for i, (t, f) in enumerate(zip(times, frames)):
        x, y = i % SHEET_COLS * fw, i // SHEET_COLS * fh
        sheet.paste(f, (x, y))
        label = f"{int(t) // 60}:{t % 60:04.1f}"
        draw.text((x + 10, y + 8), label, font=font, fill="#FFE030", stroke_width=3, stroke_fill="black")
    dest.parent.mkdir(parents=True, exist_ok=True)
    sheet.save(dest, quality=85)
    return dest


def scan(cfg, video, force=False):
    if not force and load(cfg, video):
        print(f"scan: {Path(video).name} already scanned")
        return read_json(scan_path(cfg, video))
    sc = cfg["scan"]
    duration = probe_duration(video)
    print(f"scan: {Path(video).name} ({duration / 60:.1f} min)...")
    motion, bright, loud = signals(video, duration)
    s, dead = score(motion, bright, loud)
    moments = pick_moments(s, sc["top"], sc["pre"], sc["post"])
    sheets = scan_path(cfg, video).with_suffix("")
    for i, m in enumerate(moments, 1):
        m["sheet"] = str(contact_sheet(video, m["start"], m["end"], sheets / f"m{i:02d}_{stamp(m['start'])}.jpg"))
    data = {
        "file": str(video), "mtime": Path(video).stat().st_mtime, "duration": duration,
        "dead": [int(i) for i in np.flatnonzero(dead)],
        "moments": moments,
    }
    write_json(scan_path(cfg, video), data)
    print(f"  {len(moments)} moments, {dead.mean() * 100:.0f}% dead (menus/loading) -> {sheets}/")
    for i, m in enumerate(moments, 1):
        print(f"  m{i:02d}  {stamp(m['start'])}-{stamp(m['end'])}  score {m['score']}")
    return data


def run(cfg, target=None, force=False):
    """Scan one file, a folder, or (no target) every footage pool."""
    if target:
        paths = [Path(target)]
    else:
        paths = [p for pool in cfg["footage"].values() for p in pool]
    files = collect(paths, VIDEO_EXTS)
    if not files:
        raise SystemExit("nothing to scan")
    for f in dict.fromkeys(files):
        scan(cfg, f, force=force)


def live_window(data, need, rng, tries=300):
    """A start time whose next `need` seconds have at most 1 dead second, or None."""
    dead = np.zeros(int(data["duration"]) + 1, bool)
    dead[data["dead"]] = True
    hi = data["duration"] - need - 5
    for _ in range(tries if hi > 5 else 0):
        start = rng.uniform(5, hi)
        if dead[int(start): int(start + need) + 1].sum() <= 1:
            return round(start, 2)
    return None


def cut(video, start, end, dest):
    """Frame-accurate re-encode of [start, end] at source resolution, for editing elsewhere."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-i", str(video), "-t", f"{end - start:.2f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest)], check=True)
    return dest


def cuts(cfg, target=None):
    """Every scanned moment as a raw clip: cuts/<stem>/mNN_<time>.mp4 (scans first if needed)."""
    paths = [Path(target)] if target else [p for pool in cfg["footage"].values() for p in pool]
    files = list(dict.fromkeys(collect(paths, VIDEO_EXTS)))
    if not files:
        raise SystemExit("nothing to cut")
    for f in files:
        data = scan(cfg, f)
        for i, m in enumerate(data["moments"], 1):
            dest = cfg["cuts_dir"] / f.stem / f"m{i:02d}_{stamp(m['start'])}.mp4"
            if not dest.exists():
                cut(f, m["start"], m["end"], dest)
        print(f"cuts: {len(data['moments'])} clips -> {cfg['cuts_dir'] / f.stem}/")
