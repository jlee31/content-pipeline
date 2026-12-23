"""Stage 4: pick a footage segment the length of the narration (random file, but a livelier/higher-motion
start time when the file is scanned), plus an optional music track -> bg.json.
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


def footage_files(cfg, pool="default"):
    if pool not in cfg["footage"]:
        raise SystemExit(f"no footage pool '{pool}'; pools in config.yaml: {', '.join(cfg['footage'])}")
    files = collect(cfg["footage"][pool], VIDEO_EXTS)
    if pool == "gta6" and "projects_dir" in cfg:
        from storypipe.projects import load_all
        files = list(dict.fromkeys([*files, *(p.video for p in load_all(cfg))]))
    if not files:
        raise SystemExit(f"no footage in pool '{pool}'; check 'footage' in config.yaml")
    return files


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, check=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


def run(cfg, d):
    from storypipe import scan  # scan imports this module

    need = read_json(d / "words.json")["duration"]
    pool = read_json(d / "story.json").get("bg") or "default"
    candidates = [(f, probe_duration(f)) for f in footage_files(cfg, pool)]
    candidates = [(f, dur) for f, dur in candidates if dur > need + 10]
    if not candidates:
        raise SystemExit(f"no footage file in pool '{pool}' is longer than the narration ({need:.0f}s)")
    f, dur = random.choice(candidates)
    # scanned recordings: avoid pause menus / loading screens, and prefer livelier (higher-motion) stretches
    data = scan.load(cfg, f)
    start = scan.best_window(cfg, f, data, need, random) if data else None
    if start is None:  # not `or`: a best window starting at 0.0 is a real answer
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
