"""Find the good moments in long gameplay recordings -> work/scan/<stem>.json + frame sheets.

Per second we measure loudness (crashes, explosions, gunfire, sirens) and motion (frame difference).
Moments right after a red WASTED/FAILED screen are tagged `death` and widened to include the lead-in.
Seconds that barely move or are near-black are marked dead (pause menu, map, loading screen); the
story background stage avoids them. The loudest/busiest moments become candidate meme clips, each
with a contact sheet of frames (work/scan/<stem>/m01_12m31s.jpg) to decide what's actually funny."""
import re
import subprocess
import threading
from io import BytesIO
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from storypipe import projects
from storypipe.background import VIDEO_EXTS, collect, probe_duration
from storypipe.config import read_json, write_json
from storypipe.fonts import resolve

FPS = 2                # motion is sampled at 2 frames per second
SMALL = (64, 36)       # ...on tiny greyscale frames
DEAD_MOTION = 0.8      # mean abs pixel change (0-255) below this = static screen
DEAD_BRIGHT = 14       # mean brightness below this = black / fade
SHEET_W, SHEET_COLS = 480, 4
FONT = resolve("/System/Library/Fonts/Supplemental/Arial Bold.ttf")


def scan_path(cfg, video):
    return projects.scan_file(cfg, video)


def signals_path(cfg, video):
    p = projects.signals_file(cfg, video)
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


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


def score_components(motion, loud):
    prev = np.convolve(np.pad(loud, (3, 0), mode="edge"), np.ones(3) / 3, mode="valid")[: len(loud)]
    jump = loud - prev  # dB above the previous 3 seconds
    return {
        "loud audio": np.clip(robust_z(loud), 0, None),
        "sudden audio spike": 0.5 * np.clip(jump / 3, 0, None),
        "high motion": 0.5 * np.clip(robust_z(motion), 0, None),
    }


def score(motion, bright, loud, *, components=None):
    """Interest per second: loud, sudden-loud, and high-motion seconds score high; dead seconds 0."""
    dead = (motion < DEAD_MOTION) | (bright < DEAD_BRIGHT)
    if components is None:
        components = score_components(motion, loud)
    s = sum(components.values())
    s = np.convolve(s, np.ones(3) / 3, mode="same")
    s[dead] = 0
    return s, dead


def explain_moments(moments, components):
    """Describe the main contributors within the same three seconds used to smooth the score."""
    smoothed = {label: np.convolve(values, np.ones(3) / 3, mode="same")
                for label, values in components.items()}
    for moment in moments:
        peak = moment["peak"]
        ranked = sorted(((values[peak], label) for label, values in smoothed.items()), reverse=True)
        moment["score_signals"] = {label: round(float(value), 2) for value, label in ranked}
        total = sum(value for value, _ in ranked)
        if total:
            drivers = [label for value, label in ranked if value >= total * 0.2]
            moment["score_reason"] = ", ".join(drivers).capitalize() + " near the peak."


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


DEATH_RED = 0.1        # share of a keyframe that is red-dominant (WASTED / FAILED screens) to count as a death
DEATH_LOOKBACK, DEATH_LEAD, DEATH_TAIL = 14, 32, 4


def tag_deaths(moments, pts, red, duration):
    """The loudest second of a death is the stinger over black; the action is the ~30s before the red
    WASTED/FAILED screen. For moments with a red keyframe just before their peak, tag kind=death and
    widen the window to [last red - 32s, last red + 4s] (T4 trims the final meme to 8-20s)."""
    for m in moments:
        sel = (pts >= m["peak"] - DEATH_LOOKBACK) & (pts <= m["peak"] + 2) & (red >= DEATH_RED)
        if not sel.any():
            continue
        anchor = int(pts[sel].max())
        m["kind"] = "death"
        m["start"], m["end"] = max(0, anchor - DEATH_LEAD), min(int(duration), anchor + DEATH_TAIL)


def keyframe_red(video, w=320, h=180):
    """(pts, red) per keyframe (about every 2s; ~90s of work for 3h): share of red-dominant pixels."""
    p = subprocess.Popen(["ffmpeg", "-v", "info", "-nostats", "-skip_frame", "nokey", "-i", str(video), "-an",
                          "-vf", f"scale={w}:{h},showinfo", "-fps_mode", "passthrough", "-f", "rawvideo",
                          "-pix_fmt", "rgb24", "-"], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    times = []
    reader = threading.Thread(target=lambda: times.extend(
        float(m.group(1)) for line in p.stderr if (m := re.search(rb"pts_time:([0-9.]+)", line))))
    reader.start()
    red, size = [], w * h * 3
    while len(buf := p.stdout.read(size)) == size:
        f = np.frombuffer(buf, np.uint8).reshape(h, w, 3).astype(np.int32)
        red.append(((f[..., 0] > f[..., 1] * 1.8) & (f[..., 0] > f[..., 2] * 1.8) & (f[..., 0] > 70)).mean())
    reader.join()
    p.wait()
    n = min(len(red), len(times))
    return np.array(times[:n]), np.array(red[:n])


def stamp(t):
    t = int(t)
    return f"{t // 3600}h{t // 60 % 60:02d}m{t % 60:02d}s" if t >= 3600 else f"{t // 60}m{t % 60:02d}s"


def frame_at(video, t, width=SHEET_W):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{t:.2f}", "-i", str(video), "-frames:v", "1",
                          "-vf", f"scale={width}:-2", "-f", "image2pipe", "-c:v", "png", "-"],
                         capture_output=True, check=True).stdout
    return Image.open(BytesIO(raw)).convert("RGB")


FOCUS_STEP, FOCUS_FRAMES, SHEET_FRAMES = 1.0, 10, 16


def review_times(m, dead=()):
    """Frame times for scoring one moment: every second around the event, the rest across its window.

    Evenly spaced frames sit about four seconds apart in a 30-second window, so a short crash falls between two
    of them. Dead seconds (pause menus, loading) are left out unless nothing else is there."""
    start, end = m["start"], m["end"]
    dead = set(dead)
    # A death's peak is the sting over the WASTED screen, so the action is further back.
    center = m["peak"] - 4 if m.get("kind") == "death" else m["peak"]
    span = FOCUS_STEP * (FOCUS_FRAMES - 1)
    first = max(start, min(center - span / 2, end - span))
    live = lambda t: int(t) not in dead
    times = [t for i in range(FOCUS_FRAMES) if (t := first + i * FOCUS_STEP) <= end and live(t)]
    grid = [start + i * 0.5 for i in range(int((end - start) * 2) + 1)]
    pool = [t for t in grid if live(t)] or grid
    while len(times) < SHEET_FRAMES:  # fill the widest gap each time
        t = max(pool, key=lambda t: min((abs(t - u) for u in times), default=end - start))
        if times and min(abs(t - u) for u in times) < 0.4:
            break
        times.append(t)
    return sorted(round(t, 2) for t in times)


def contact_sheet(video, start, end, dest, n=8, times=None):
    """n frames evenly across [start, end], or the given times, timestamped, in a 4-wide grid."""
    times = times or [start + (end - start) * i / max(1, n - 1) for i in range(n)]
    frames = [frame_at(video, min(t, end - 0.05)) for t in times]
    fw, fh = frames[0].size
    rows = (len(times) + SHEET_COLS - 1) // SHEET_COLS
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
    np.savez_compressed(signals_path(cfg, video), motion=motion, bright=bright, loud=loud)
    components = score_components(motion, loud)
    s, dead = score(motion, bright, loud, components=components)
    top = int(round(sc["top"] * max(1.0, duration / 3600)))  # `top` is per hour of footage
    moments = pick_moments(s, top, sc["pre"], sc["post"])
    explain_moments(moments, components)
    pts, red = keyframe_red(video)
    tag_deaths(moments, pts, red, duration)
    sheets = projects.sheets_dir(cfg, video)
    for i, m in enumerate(moments, 1):
        m["sheet"] = str(contact_sheet(video, m["start"], m["end"], sheets / f"m{i:02d}_{stamp(m['start'])}.jpg"))
    data = {
        "file": str(video), "mtime": Path(video).stat().st_mtime, "duration": duration,
        "dead": [int(i) for i in np.flatnonzero(dead)],
        "scan_candidates": moments, "moments": [],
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
        from storypipe.clip_review import review
        review(cfg, f, scan(cfg, f, force=force))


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


def best_window(cfg, video, data, need, rng, tries=40):
    """Like live_window, but among the live candidates it finds, returns the one with the highest mean
    motion (so story backgrounds land on livelier gameplay instead of a uniformly random non-dead stretch).
    Falls back to live_window's plain behavior if the recording's motion signal (work/scan/<stem>.npz)
    isn't available."""
    try:
        motion = np.load(signals_path(cfg, video))["motion"]
    except (FileNotFoundError, KeyError):
        return live_window(data, need, rng, tries)

    dead = np.zeros(int(data["duration"]) + 1, bool)
    dead[data["dead"]] = True
    hi = data["duration"] - need - 5
    best, best_score = None, -1
    for _ in range(tries if hi > 5 else 0):
        start = rng.uniform(5, hi)
        s, e = int(start), int(start + need)
        if dead[s: e + 1].sum() > 1:
            continue
        m = motion[s:e].mean() if e <= len(motion) else -1
        if m > best_score:
            best, best_score = round(start, 2), m
    return best


def cut(video, start, end, dest):
    """Frame-accurate re-encode of [start, end] at source resolution, for editing elsewhere."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-ss", f"{start:.2f}", "-i", str(video), "-t", f"{end - start:.2f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dest)], check=True)
    return dest


def cuts(cfg, target=None, only_flags=False):
    """Every scanned moment as a raw clip: output/cuts/<stem>/mNN_<time>.mp4 (scans first if needed), plus every
    hand flag (Storydesk) as output/cuts/<stem>/flag-NN_<time>.mp4. only_flags: just the flags, no scan."""
    from storypipe import flags as flagmod
    paths = [Path(target)] if target else [p for pool in cfg["footage"].values() for p in pool]
    files = list(dict.fromkeys(collect(paths, VIDEO_EXTS)))
    if not files:
        raise SystemExit("nothing to cut")
    for f in files:
        marked = flagmod.load(cfg, f)
        n = 0
        if not only_flags:
            from storypipe.clip_review import review
            data = review(cfg, f, scan(cfg, f))
            for i, m in enumerate(data["moments"], 1):
                dest = projects.cuts_dir(cfg, f) / f"m{i:02d}_{stamp(m['start'])}.mp4"
                if not dest.exists():
                    cut(f, m["start"], m["end"], dest)
            n = len(data["moments"])
        duration = probe_duration(f) if marked else None
        for i, fl in enumerate(marked, 1):
            from storypipe.flag_window import resolve
            start, end = resolve(cfg, f, fl, duration)
            dest = projects.cuts_dir(cfg, f) / f"flag-{i:02d}_{stamp(start)}.mp4"
            if not dest.exists():
                cut(f, start, end, dest)
        print(f"cuts: {n} moments + {len(marked)} flags -> {projects.cuts_dir(cfg, f)}/")


def drive_windows(motion, dead, length, n, min_gap=30):
    """Up to n non-overlapping `length`-second windows of steady movement: no more than 2 dead seconds,
    and the quietest 10 seconds still moving. Ranked by median motion (fast driving beats walking)."""
    live = motion[~dead]
    if len(live) < length:
        return []
    floor = np.percentile(live, 35)
    cands = []
    for start in range(0, len(motion) - length, 5):
        win, d = motion[start: start + length], dead[start: start + length]
        if d.sum() > 2:
            continue
        roll = np.convolve(win, np.ones(10) / 10, mode="valid")
        if roll.min() < floor:
            continue
        cands.append((float(np.median(win)), start))
    picked = []
    for med, start in sorted(cands, reverse=True):
        if all(abs(start - s) >= length + min_gap for _, s in picked):
            picked.append((med, start))
        if len(picked) == n:
            break
    return [{"start": s, "end": s + length, "motion": round(m, 2)} for m, s in sorted(picked, key=lambda x: x[1])]


def drives(cfg, target=None, length=60, n=12):
    """Find steady driving stretches in scanned recordings -> sheets in work/scan/<stem>/drives/ and
    raw clips in output/cuts/<stem>/drives/. Look at the sheets; delete the clips that aren't driving."""
    paths = [Path(target)] if target else [p for pool in cfg["footage"].values() for p in pool]
    for f in dict.fromkeys(collect(paths, VIDEO_EXTS)):
        data = scan(cfg, f)
        npz = signals_path(cfg, f)
        if not npz.exists():
            data = scan(cfg, f, force=True)
        sig = np.load(npz)
        dead = np.zeros(len(sig["motion"]), bool)
        dead[[i for i in data["dead"] if i < len(dead)]] = True
        wins = drive_windows(sig["motion"], dead, int(length), int(n))
        sheets = projects.sheets_dir(cfg, f) / "drives"
        for i, w in enumerate(wins, 1):
            name = f"d{i:02d}_{stamp(w['start'])}"
            w["sheet"] = str(contact_sheet(f, w["start"], w["end"], sheets / f"{name}.jpg", n=12))
            dest = projects.cuts_dir(cfg, f) / "drives" / f"{name}.mp4"
            if not dest.exists():
                cut(f, w["start"], w["end"], dest)
            w["clip"] = str(dest)
            print(f"  {name}  {stamp(w['start'])}-{stamp(w['end'])}  motion {w['motion']}", flush=True)
        data["drives"] = wins
        write_json(scan_path(cfg, f), data)
        print(f"drives: {len(wins)} x {length}s -> {projects.cuts_dir(cfg, f) / 'drives'}/")
