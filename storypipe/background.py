"""Stage 4: pick a random footage segment the length of the narration, plus an optional
music track -> bg.json.
The cut itself happens in render, so this stage is instant and re-rollable."""
import json
import random
import subprocess
from pathlib import Path

from storypipe.config import read_json, write_json

VIDEO_EXTS = {".mp4", ".mov", ".mkv"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".flac", ".ogg"}


def collect(paths, exts):
    files = []
    for p in paths:
        if p.is_dir():
            files += sorted(f for f in p.iterdir() if f.suffix.lower() in exts)
        elif p.exists():
            files.append(p)
    return files


def footage_files(cfg):
    files = collect(cfg["footage"], VIDEO_EXTS)
    if not files:
        raise SystemExit("no footage found; check 'footage' in config.yaml")
    return files


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


def run(cfg, d):
    need = read_json(d / "words.json")["duration"]
    candidates = [(f, probe_duration(f)) for f in footage_files(cfg)]
    candidates = [(f, dur) for f, dur in candidates if dur > need + 10]
    if not candidates:
        raise SystemExit(f"no footage file is longer than the narration ({need:.0f}s)")
    f, dur = random.choice(candidates)
    start = round(random.uniform(5, dur - need - 5), 2)
    music = pick_music(cfg)
    write_json(d / "bg.json", {"file": str(f), "start": start, "duration": need, "music": music})
    print(f"background: {f.name} @ {start:.1f}s for {need:.1f}s")
    print(f"music: {Path(music['file']).name} @ {music['start']:.1f}s" if music else "music: none")


def pick_music(cfg):
    tracks = collect(cfg["music"]["paths"], AUDIO_EXTS)
    if not tracks:
        return None
    track = random.choice(tracks)
    dur = probe_duration(track)
    # skip intros; the track loops in render if the story outlasts it
    return {"file": str(track), "start": round(random.uniform(0, dur * 0.5), 2)}
