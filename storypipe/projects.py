"""Recording projects and their legacy path fallbacks."""
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from storypipe.config import ROOT


@dataclass
class Project:
    slug: str
    name: str
    recording: str
    status: str
    created: str
    folder: Path

    @property
    def video(self):
        return self.folder / self.recording


def read(folder):
    try:
        lines = (folder / "project.yaml").read_text().splitlines()
    except (OSError, UnicodeError):
        return None
    fields = dict(line.split(": ", 1) for line in lines if ": " in line)
    recording = fields.get("recording")
    if not recording or Path(recording).name != recording or recording == "..":
        return None
    return Project(folder.name, fields.get("name", folder.name), recording,
                   fields.get("status", "active"), fields.get("created", ""), folder)


def write(project):
    project.folder.mkdir(parents=True, exist_ok=True)
    data = "".join(f"{key}: {getattr(project, key)}\n"
                   for key in ("name", "recording", "status", "created"))
    (project.folder / "project.yaml").write_text(data)


def load_all(cfg):
    projects = [item for folder in sorted(cfg["projects_dir"].glob("*"))
                if (item := read(folder)) and item.video.is_file()]
    return sorted(projects, key=lambda item: item.created, reverse=True)


def of_video(cfg, video):
    if "projects_dir" not in cfg:
        return None
    path = Path(video).resolve()
    if path.parent.parent == cfg["projects_dir"].resolve():
        project = read(path.parent)
        if project and project.video == path:
            return project
    return None


def default_name(stem):
    try:
        dt = datetime.strptime(stem, "%Y-%m-%d %H-%M-%S")
    except ValueError:
        return stem
    return f"{dt:%b} {dt.day} {dt:%H:%M}"


def slugify(name):
    return re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")[:40].rstrip("-")


def _artifact(cfg, video, local, legacy, suffix=".json"):
    project = of_video(cfg, video)
    if project:
        return project.folder / local
    return cfg["work_dir"] / legacy / (Path(video).stem + suffix)


def scan_file(cfg, video):
    return _artifact(cfg, video, "scan/scan.json", "scan")


def signals_file(cfg, video):
    return _artifact(cfg, video, "scan/signals.npz", "scan", ".npz")


def sheets_dir(cfg, video):
    return _artifact(cfg, video, "scan", "scan", "")


def find_file(cfg, video):
    return _artifact(cfg, video, "scan/find.json", "find")


def flags_file(cfg, video):
    return _artifact(cfg, video, "flags.json", "flags")


def cuts_dir(cfg, video):
    project = of_video(cfg, video)
    return project.folder / "cuts" if project else cfg["cuts_dir"] / Path(video).stem


def _legacy_memes(cfg):
    return cfg.get("memes_dir", cfg.get("root", ROOT) / "content/gta/memes")


def memes_dir(cfg, video):
    project = of_video(cfg, video)
    return project.folder / "memes" if project else _legacy_memes(cfg)


def meme_files(cfg):
    files = list(_legacy_memes(cfg).glob("*.md"))
    if "projects_dir" in cfg:
        files.extend(sorted(cfg["projects_dir"].glob("*/memes/*.md")))
    return sorted(files, key=lambda path: path.name)


def meme_path(cfg, meme_id):
    return next((path for path in meme_files(cfg) if path.stem == meme_id), None)


def unique_meme_id(cfg, base):
    taken = {path.stem for path in meme_files(cfg)}
    return _available(base, taken)


def _available(base, taken):
    candidate = base
    count = 1
    while candidate in taken:
        count += 1
        candidate = f"{base}-{count}"
    return candidate
