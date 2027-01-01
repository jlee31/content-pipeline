"""Recording projects and their legacy path fallbacks."""
import json
import os
import shutil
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


def rank_dir(cfg, video):
    """Ranker picks. The notebooks still write work/rank/<stem>/, so readers check both."""
    project = of_video(cfg, video)
    return project.folder / "scan/rank" if project else cfg["work_dir"] / "rank" / Path(video).stem


def _legacy_memes(cfg):
    return cfg.get("memes_dir", cfg.get("root", ROOT) / "content/gta/unsorted")


def memes_dir(cfg, video):
    project = of_video(cfg, video)
    return project.folder / "memes" if project else _legacy_memes(cfg)


def meme_files(cfg):
    files = list(_legacy_memes(cfg).glob("*.md"))
    if "projects_dir" in cfg:
        files.extend(sorted(cfg["projects_dir"].glob("*/memes/*.md")))
    return sorted((p for p in files if not (p.name.startswith(".") and ".editor-" in p.name)), key=lambda p: p.name)


def canonical_memes(cfg):
    """One draft per global output id, using the same precedence as meme_path."""
    by_id = {}
    for path in meme_files(cfg):
        by_id.setdefault(path.stem, path)
    return list(by_id.values())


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


def _name(value):
    if not value.strip() or len(value.splitlines()) != 1:
        raise SystemExit("Project name must be one nonempty line")
    return value.strip()


def _get(cfg, slug):
    folder = cfg["projects_dir"] / slug
    if not slug or Path(slug).name != slug or slug == ".." or folder.is_symlink():
        raise SystemExit("Invalid project slug")
    project = read(folder)
    if not project:
        raise SystemExit(f"Unknown project: {slug}")
    return project


def rename(cfg, slug, name):
    item = _get(cfg, slug)
    item.name = _name(name)
    write(item)
    return item


def set_status(cfg, slug, status):
    if status not in ("active", "archived"):
        raise SystemExit(f"Invalid project status: {status}")
    item = _get(cfg, slug)
    item.status = status
    write(item)
    return item


def delete(cfg, slug):
    """Move a project folder to the Trash so a mistaken delete can be undone from Finder."""
    item = _get(cfg, slug)
    trash = Path(cfg.get("trash_dir", Path.home() / ".Trash"))
    trash.mkdir(parents=True, exist_ok=True)
    taken = {path.name for path in trash.iterdir()}
    shutil.move(item.folder, trash / _available(item.slug, taken))
    return item


def _memes_by_video(cfg):
    by_video = {}
    for path in meme_files(cfg):
        text = path.read_text()
        header = text.partition("\n---")[0]
        matches = list(re.finditer(r"(?im)^[ \t]*clip:[ \t]*(.*)$", header))
        if matches:
            match = matches[-1]
            clip = match[1].split("  #")[0].strip()
            video = (cfg["root"] / clip).resolve()
            by_video.setdefault(video, []).append((path, text, match.start(1), len(clip)))
    return by_video


def _legacy(cfg, video):
    return {
        scan_file(cfg, video): "scan/scan.json",
        signals_file(cfg, video): "scan/signals.npz",
        sheets_dir(cfg, video): "scan",
        find_file(cfg, video): "scan/find.json",
        find_file(cfg, video).with_suffix(""): "scan/find",
        flags_file(cfg, video): "flags.json",
        cuts_dir(cfg, video): "cuts",
        rank_dir(cfg, video): "scan/rank",
    }


def _rewrite_cache(path, item, relative, legacy):
    try:
        data = json.loads(path.read_text())
    except ValueError as exc:
        raise SystemExit(f"Cannot migrate {path}: {exc}") from exc

    def update(value):
        if isinstance(value, dict):
            for key, child in value.items():
                if key in ("sheet", "clip") and isinstance(child, str):
                    for old, local in legacy.items():
                        if old.is_dir() and Path(child).is_relative_to(old):
                            value[key] = str(item.folder / local / Path(child).relative_to(old))
                            break
                else:
                    update(child)
        elif isinstance(value, list):
            for child in value:
                update(child)

    update(data)
    if isinstance(data, dict):
        if "file" in data:
            data["file"] = relative
        if "video" in data:
            data["video"] = str(item.video)
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def _plan(cfg, video, name, taken, memes):
    if not video.is_file():
        raise SystemExit(f"Recording missing: {video}")
    if video.is_relative_to(cfg["projects_dir"].resolve()):
        raise SystemExit("Recording already in a project")
    if video.suffix.lower() not in {".mov", ".mkv", ".mp4"} or len(video.name.splitlines()) != 1:
        raise SystemExit(f"Invalid recording: {video}")
    name = _name(name or default_name(video.stem))
    slug = _available(slugify(name) or "project", taken)
    taken.add(slug)
    item = Project(slug, name, video.name, "active", datetime.now().date().isoformat(),
                   cfg["projects_dir"] / slug)
    relative = item.video.relative_to(cfg["root"]).as_posix()
    moves = [(video, item.video, None)]
    legacy = _legacy(cfg, video)
    for path, local in legacy.items():
        if not path.exists():
            continue
        dest = item.folder / local
        if local in ("scan", "cuts"):
            moves.extend((child, dest / child.name, None) for child in sorted(path.iterdir()))
        else:
            content = None
            if local in ("scan/scan.json", "scan/find.json"):
                content = _rewrite_cache(path, item, relative, legacy)
            moves.append((path, dest, content))
    peek = cfg["work_dir"] / "scan/peek"
    if peek.is_dir():
        for path in sorted(peek.iterdir()):
            if path.name.startswith(video.stem + "_"):
                moves.append((path, item.folder / "scan/peek" / path.name, None))
    for path, text, start, length in memes:
        content = text[:start] + relative + text[start + length:]
        moves.append((path, item.folder / "memes" / path.name, content))
    return item, moves


def _apply(plans, dry_run):
    sources, targets = set(), set()
    for _, moves in plans:
        for src, dst, _ in moves:
            if src in sources or dst in targets or src.is_symlink():
                raise SystemExit(f"Ambiguous project move: {src} -> {dst}")
            sources.add(src)
            targets.add(dst)
            if dry_run:
                print(f"move {src} -> {dst}")
    if dry_run:
        return
    for item, moves in plans:
        item.folder.mkdir(parents=True)
        moved = []
        try:
            for name in ("scan", "cuts", "memes"):
                (item.folder / name).mkdir()
            for src, dst, content in moves:
                dst.parent.mkdir(parents=True, exist_ok=True)
                if dst.exists():
                    raise SystemExit(f"Destination exists: {dst}")
                original = (src.read_bytes(), src.stat()) if content is not None else None
                if src.is_dir():
                    shutil.move(src, dst)
                else:
                    src.rename(dst)
                moved.append((src, dst, original))
                if dst == item.video:
                    write(item)
                if original:
                    dst.write_text(content)
                    stat = original[1]
                    os.utime(dst, ns=(stat.st_atime_ns, stat.st_mtime_ns))
        except BaseException:
            # Restore originals on a failed move. Only move back files moved by this invocation.
            for src, dst, original in reversed(moved):
                if src.exists():
                    raise RuntimeError(f"Cannot restore {dst}: {src} now exists")
                if original:
                    data, stat = original
                    dst.write_bytes(data)
                    os.utime(dst, ns=(stat.st_atime_ns, stat.st_mtime_ns))
                dst.rename(src)
            raise


def create(cfg, recording, name=None, *, dry_run=False):
    video = (cfg["root"] / recording).resolve()
    taken = {path.name for path in cfg["projects_dir"].glob("*")}
    plan = _plan(cfg, video, name, taken, _memes_by_video(cfg).get(video, []))
    _apply([plan], dry_run)
    return plan[0]


def migrate(cfg, *, dry_run=False):
    recordings = cfg["root"] / "content/gta/recordings"
    folders = [recordings, recordings / "clips", *(cfg["root"] / "videos").glob("*")]
    videos = {path.resolve() for folder in folders if folder.is_dir()
              for path in folder.iterdir() if path.is_file() and path.suffix.lower() in {".mov", ".mkv", ".mp4"}}
    memes = _memes_by_video(cfg)
    taken = {path.name for path in cfg["projects_dir"].glob("*")}
    plans = []
    for video in sorted(videos):
        if not of_video(cfg, video) and (video in memes or any(path.exists() for path in _legacy(cfg, video))):
            plans.append(_plan(cfg, video, None, taken, memes.get(video, [])))
    _apply(plans, dry_run)
    return [item for item, _ in plans]
