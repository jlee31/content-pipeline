"""Import a normalized audio excerpt (YouTube URL or local audio file) and its beat marker."""
import json
import re
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from storypipe.config import ROOT


def download(url, dest_dir):
    try:
        import yt_dlp
    except ImportError:
        raise SystemExit("The sound command requires yt-dlp. Install requirements.txt.")
    options = {"format": "bestaudio/best", "outtmpl": str(dest_dir / "src.%(ext)s"),
               "quiet": True, "noplaylist": True}
    with yt_dlp.YoutubeDL(options) as client:
        data = client.extract_info(url, download=True)
        return Path(client.prepare_filename(data)), data["title"]


def _file(cfg, name):
    stem = name.removesuffix(".m4a")
    if not stem or Path(stem).name != stem or stem in {".", ".."}:
        raise SystemExit(f"invalid sound name: {name}")
    return ROOT / cfg["sounds"]["dir"] / f"{stem}.m4a"


def info(cfg, name):
    path = _file(cfg, name)
    metadata = path.with_suffix(".json")
    if not path.is_file() or not metadata.is_file():
        raise SystemExit(f"sound not found: {name}")
    return {**json.loads(metadata.read_text()), "file": path}


def fetch(cfg, url, start, end, name=None, drop=None, force=False, *, version=None):
    from storypipe.meme import media_duration

    if not 0 <= start < end or end - start > 60:
        raise SystemExit("sound range must start at or after zero and last up to 60 seconds")
    if drop is None:
        drop = start
    if not start <= drop < end:
        raise SystemExit("drop must be inside the sound range")

    directory = ROOT / cfg["sounds"]["dir"]
    directory.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=directory) as temp:
        local = Path(url).expanduser()
        if not local.is_file() and not local.is_absolute() and (ROOT / local).is_file():
            local = ROOT / local  # assets/music/<song> from Storydesk or another folder
        if version is not None and not local.is_file():
            raise ValueError("song disappeared during import")
        src, title = (local, local.stem) if local.is_file() else download(url, Path(temp))
        if name is None:
            name = re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:48] or "sound"
        out = _file(cfg, name)
        sidecar = out.with_suffix(".json")
        if not force and (out.exists() or sidecar.exists()):
            raise SystemExit(f"{out} exists, use --force to replace it")
        if end > media_duration(src):
            raise SystemExit("sound range goes past the end of the video")
        audio = Path(temp) / "trim.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-ss", str(start), "-to", str(end), "-i", src,
                        "-vn", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-c:a", "aac",
                        "-b:a", "192k", "-ar", "48000", "-ac", "2", audio], check=True)
        data = {"url": url, "title": title, "start": start, "end": end, "drop": drop - start}
        metadata = audio.with_suffix(".json")
        metadata.write_text(json.dumps(data, indent=2))
        if version is not None and song_version(src) != version:
            raise ValueError("song changed during import")
        audio.replace(out)
        metadata.replace(sidecar)
    return out


# Songs dropped in assets/music/ import themselves (Storydesk runs `storypipe sound` with no arguments).
MUSIC_DIR = "assets/music"
AUDIO = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"}
LONGEST = 60
LEAD_IN = 10  # seconds of build before the drop


def loudness(path):
    """Momentary loudness (LUFS) for each second of the file."""
    err = subprocess.run(["ffmpeg", "-nostats", "-i", str(path), "-af", "ebur128=peak=none", "-f", "null", "-"],
                         capture_output=True, text=True, check=True, timeout=120).stderr
    seconds = {}
    for t, m in re.findall(r"t:\s*([\d.]+)\s+TARGET.*?M:\s*(-?[\d.]+)", err):
        seconds.setdefault(int(float(t)), []).append(float(m))
    if not seconds:
        raise ValueError(f"ffmpeg returned no loudness levels for {path}")
    return [max(sum(v) / len(v), -70.0) for _, v in sorted(seconds.items())]


def best_part(levels, length):
    """(start, end, drop) in song seconds: the loudest minute, starting LEAD_IN before its biggest rise."""
    n = len(levels)
    if length <= LONGEST or n <= LONGEST:
        return 0.0, min(length, LONGEST), 0.0
    loudest = max(range(n - LONGEST + 1), key=lambda s: sum(levels[s:s + LONGEST]))
    rises = range(max(4, loudest - LEAD_IN), min(n - 4, loudest + LONGEST - 4))  # the jump into it counts
    drop = max(rises, key=lambda t: sum(levels[t:t + 4]) - sum(levels[t - 4:t]), default=loudest)
    start = max(0, min(drop - LEAD_IN, length - LONGEST))
    return float(start), float(min(length, start + LONGEST)), float(drop)


def song_name(stem):
    """`Harry Styles - Sign of the Times (Lyrics) 48KBPS` -> `harry-styles-sign-of-the-times`."""
    clean = re.sub(r"[(\[][^)\]]*[)\]]|\b\d+\s*kbps\b", " ", stem, flags=re.I)
    return re.sub(r"[^a-z0-9]+", "-", clean.lower()).strip("-")[:48].strip("-") or "song"


def pending(cfg):
    """Audio files in assets/music/ that no imported sound came from."""
    folder = ROOT / MUSIC_DIR
    used = set()
    for sidecar in (ROOT / cfg["sounds"]["dir"]).glob("*.json"):
        try:
            used.add(str(json.loads(sidecar.read_text()).get("url", "")))
        except (OSError, ValueError):
            continue
    files = sorted(p for p in folder.glob("*") if p.is_file() and p.suffix.lower() in AUDIO) if folder.is_dir() else []
    return [p for p in files if f"{MUSIC_DIR}/{p.name}" not in used and str(p) not in used]


def song_version(path):
    stat = path.stat()
    return f"{stat.st_size}:{stat.st_mtime_ns}:{MUSIC_DIR}/{path.name}"


def sync(cfg, settled=None):
    """Import every new song in assets/music/. Returns how many failed."""
    from storypipe.meme import media_duration

    songs = pending(cfg)
    if not songs:
        print("No new songs in assets/music/.")
    failed = 0
    for path in songs:
        name, n = song_name(path.stem), 2
        while _file(cfg, name).exists() or _file(cfg, name).with_suffix(".json").exists():
            name, n = f"{song_name(path.stem)[:45]}-{n}", n + 1
        try:
            version = song_version(path)
            if settled is not None and version not in settled:
                continue
            length = media_duration(path)
            start, end, drop = best_part(loudness(path), length)
            fetch(cfg, f"{MUSIC_DIR}/{path.name}", start, end, name, drop, version=version)
        except (SystemExit, subprocess.SubprocessError, OSError, ValueError) as exc:
            failed += 1
            print(f"Could not import {path.name}: {exc}", flush=True)
            continue
        print(f"Imported {path.name} as {name}: {start:g}-{end:g}s, drop {drop - start:g}s in", flush=True)
    return failed
