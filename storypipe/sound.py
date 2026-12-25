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


def fetch(cfg, url, start, end, name=None, drop=None, force=False):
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
        audio.replace(out)
        metadata.replace(sidecar)
    return out
