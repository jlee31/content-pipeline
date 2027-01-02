import json
import shutil
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def load(path=ROOT / "config.yaml"):
    from storypipe import fonts

    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load(Path(path).read_text())
    cfg["root"] = ROOT
    cfg["projects_dir"] = ROOT / cfg.get("projects_dir", "content/gta/projects")
    cfg["work_dir"] = ROOT / cfg["work_dir"]
    cfg["secrets_dir"] = ROOT / cfg.get("secrets_dir", "secrets")  # login tokens + OAuth clients
    cfg["review_dir"] = ROOT / cfg["review_dir"]
    cfg["stories_dir"] = ROOT / cfg["stories_dir"]
    cfg["scripts_dir"] = ROOT / cfg["scripts_dir"]
    cfg["memes_dir"] = ROOT / cfg["memes"]["dir"]
    cfg["cuts_dir"] = ROOT / cfg.get("cuts_dir", "cuts")
    cfg["posted_file"] = ROOT / cfg.get("posted_file", "posted.txt")
    pools = cfg["footage"] if isinstance(cfg["footage"], dict) else {"default": cfg["footage"]}
    cfg["footage"] = {name: [ROOT / p for p in paths] for name, paths in pools.items()}
    cfg["music"]["paths"] = [ROOT / p for p in cfg["music"]["paths"]]
    return fonts.resolve_cfg(cfg)


def story_dir(cfg, story_id):
    d = cfg["work_dir"] / story_id
    if not d.exists():
        raise SystemExit(f"no story '{story_id}' in {cfg['work_dir']}")
    return d


def posted(cfg):
    """Ids already uploaded (and removed from output/review/), so batch/memes don't render them again."""
    p = cfg["posted_file"]
    return set(p.read_text().split()) if p.exists() else set()


def done(cfg, item_id):
    return item_id in posted(cfg) or (cfg["review_dir"] / f"{item_id}.mp4").exists()


def archived_caption(cfg, item_id):
    return Path(cfg["work_dir"]) / "posted-captions" / f"{item_id}.txt"


def mark_posted(cfg, ids, *, platforms=None, by=None, at=None):
    """Add ids to posted.txt and delete their output/review/ files. Returns the ids marked.

    Snapshots are captured first so creative metadata survives review-file deletion.
    Optional platforms/by/at cover hand-posts that never went through publish.run.
    """
    from storypipe import db, snapshots  # late import: db has no dependency on config

    new = [i for i in ids if i not in posted(cfg)]
    for i in ids:
        caption = cfg["review_dir"] / f"{i}.txt"
        if caption.is_file():
            archive = archived_caption(cfg, i)
            archive.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(caption, archive)
    # Freeze only ids being marked now. A later posted re-run must not save an edited draft.
    for i in new:
        snapshots.freeze_creative(cfg, i)
    snapshots.capture_for_posted(cfg, ids, platforms=platforms, by=by, at=at)
    with cfg["posted_file"].open("a") as f:
        f.writelines(f"{i}\n" for i in new)
    for i in ids:
        for ext in (".mp4", ".jpg", ".txt"):
            (cfg["review_dir"] / f"{i}{ext}").unlink(missing_ok=True)
    for i in ids:
        db.set_status(cfg, i, "posted")
    return new


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False))
