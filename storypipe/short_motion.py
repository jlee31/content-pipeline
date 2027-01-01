# Short-scene merging, crop commands and audio emphasis adapted from the MIT-licensed
# OpenShorts scene_detection.py, reframe_v2.py and punch_in.py.
# Copyright (c) 2024 OpenShorts. See THIRD_PARTY/OpenShorts/LICENSE.
"""Gameplay-specific motion framing. Sample small frames and reset the crop at hard cuts."""
import math
import subprocess

import numpy as np

RATE = 6
WIDTH, HEIGHT = 144, 80


def _merge_short_scenes(bounds, fps, min_sec):
    """Absorb scenes shorter than min_sec into a neighbor. Ultra-short scenes
    cause camera-snap bursts and starve the per-scene strategy sampling."""
    if len(bounds) <= 1 or min_sec <= 0:
        return bounds
    min_frames = max(1, int(round(min_sec * float(fps))))

    merged = []
    for s, e in bounds:
        if merged and (e - s) < min_frames:
            merged[-1] = (merged[-1][0], e)
        else:
            merged.append((s, e))
    # The first scene can still be short — fold it into the one after it.
    if len(merged) > 1 and (merged[0][1] - merged[0][0]) < min_frames:
        merged[1] = (merged[0][0], merged[1][1])
        merged.pop(0)
    return merged


def dedupe_sendcmd_lines(xs, fps, target="crop@c"):
    """sendcmd lines setting crop x per frame, deduped to change-points.

    Timestamps are relative to the segment (the render seeks per scene).
    """
    lines = []
    prev = None
    for i, x in enumerate(xs):
        if x != prev:
            lines.append(f"{i / fps:.4f} {target} x {x};")
            prev = x
    return lines


def emphasis_times(envelope, window=0.2, min_gap=8.0, prominence=.60):
    """Audio peaks above the clip's own median, with a minimum gap."""
    if not len(envelope):
        return []
    values = np.asarray(envelope, dtype=float)
    baseline = float(np.median(values))
    peak = float(values.max())
    if peak - baseline <= 1e-6:
        return []

    threshold = baseline + (peak - baseline) * prominence
    times = []
    last = -1e9
    for i, v in enumerate(values):
        t = i * window
        if v >= threshold and t - last >= min_gap:
            times.append(round(t, 3))
            last = t
    return times


def _samples(video, start, duration):
    """Bound memory even for long OBS captures. Exclude HUD and subtitles from motion votes."""
    cmd = ["ffmpeg", "-nostdin", "-v", "error", "-ss", str(start), "-t", str(duration),
           "-i", str(video), "-an", "-vf", f"fps={RATE},scale={WIDTH}:{HEIGHT}:flags=area,format=gray",
           "-f", "rawvideo", "-"]
    last = last_hist = None
    previous = 0.
    with subprocess.Popen(cmd, stdout=subprocess.PIPE) as proc:
        while raw := proc.stdout.read(WIDTH * HEIGHT):
            if len(raw) != WIDTH * HEIGHT:
                raise SystemExit("Incomplete motion frame.")
            frame = np.frombuffer(raw, np.uint8).reshape(HEIGHT, WIDTH)[6:-13].astype(np.float32)
            hist = np.bincount((frame / 16).astype(int).ravel(), minlength=16) / frame.size
            cut, x = False, np.nan
            if last is not None:
                diff = np.abs(frame - last)
                mean = float(diff.mean())
                # A cut must change the distribution as well as individual pixels.
                shift = abs(hist - last_hist).sum()
                cut = (mean > 20 and shift > .62) or (mean > 33 and shift > .28) or mean > max(45, previous * 3)
                previous = mean
                if not cut:
                    weights = np.maximum(diff - max(12, mean * 1.6), 0).sum(axis=0)
                    if weights.sum() > frame.size * .12:
                        x = np.average((np.arange(WIDTH) + .5) / WIDTH, weights=weights)
            yield cut, x
            last, last_hist = frame, hist
        if proc.wait():
            raise SystemExit("FFmpeg could not read the recording for scene detection.")


def analyze(video, start, duration):
    centers, edges = [], [0]
    for cut, center in _samples(video, start, duration):
        if cut:
            edges.append(len(centers))
        centers.append(center)
    edges.append(len(centers))
    bounds = _merge_short_scenes(list(zip(edges, edges[1:])), RATE, .5)
    return np.array(centers), bounds


def scenes(video, duration):
    _, bounds = analyze(video, 0, duration)
    return [round(start / RATE, 3) for start, _ in bounds[1:]]


def follow(item, folder, src, width, height, fps):
    """Write only crop position changes, interpolating within a shot, never across a cut."""
    sw, sh = src
    crop = 2 * int(sh * width / height / 2)
    if crop < 2 or crop >= sw:
        return f"scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
    centers, bounds = analyze(item["clip"], item["start"], item["end"] - item["start"])
    n = math.ceil(item["duration"] * fps)
    from storypipe import ramp
    ramps = item.get("ramps", [])
    times = np.arange(n) * item["speed"] / fps
    if ramps:
        times = np.array([ramp.footage(ramps, t, item["end"] - item["start"]) for t in times])
    samples = times * RATE
    pos = np.full(n, .5)
    for a, b in bounds:
        xs = centers[a:b]
        valid = np.flatnonzero(np.isfinite(xs))
        if not len(valid):
            continue
        xs = np.interp(np.arange(b-a), valid, xs[valid])
        smooth = np.convolve(np.pad(xs, 2, mode="edge"), np.array([1, 2, 3, 2, 1]) / 9, "valid")
        # Resist shake and lock to a fresh target at the start of the next shot.
        for i in range(1, len(smooth)):
            step = smooth[i] - smooth[i-1]
            smooth[i] = smooth[i-1] + (np.clip(step, -.04, .04) if abs(step) > .025 else 0)
        lo, hi = np.searchsorted(samples, [a, b])
        pos[lo:hi] = np.interp(samples[lo:hi], np.arange(a, b), smooth)
    xs = (np.clip(pos * sw - crop/2, 0, sw - crop) / 2).round().astype(int) * 2
    commands = folder / "focus.txt"
    commands.write_text("\n".join(dedupe_sendcmd_lines(xs, fps)) + "\n")
    # Escape both the filter option and the outer graph. Only numbers enter the command file.
    name = str(commands.resolve())
    for specials in ("\\':", "\\'[],;"):
        name = "".join(("\\" if c in specials else "") + c for c in name)
    return (f"sendcmd=f={name},crop@c={crop}:{sh}:{xs[0]}:0,"
            f"scale={width}:{height}:flags=lanczos,setsar=1")


def impacts(video, edits, track):
    """Measure mono 200 ms windows on the edited timeline (not source time)."""
    samples = []
    for edit in edits:
        duration = edit["end"] - edit["start"]
        result = subprocess.run([
            "ffmpeg", "-v", "error", "-nostdin", "-ss", str(edit["start"]), "-t", str(duration),
            "-i", str(video), "-map", f"0:a:{track - 1}", "-ac", "1", "-ar", "8000", "-f", "f32le", "-",
        ], capture_output=True, check=True)
        n = round(duration * 8000)
        pcm = np.frombuffer(result.stdout, "<f4")[:n]
        samples.append(np.pad(pcm, (0, n - len(pcm))))
    pcm = np.concatenate(samples)
    blocks = np.pad(pcm, (0, -len(pcm) % 1600)).reshape(-1, 1600)
    return emphasis_times(np.sqrt(np.mean(blocks ** 2, axis=1)))
