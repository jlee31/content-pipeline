import json
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


def load(path=ROOT / "config.yaml"):
    load_dotenv(ROOT / ".env")
    cfg = yaml.safe_load(Path(path).read_text())
    cfg["work_dir"] = ROOT / cfg["work_dir"]
    cfg["review_dir"] = ROOT / cfg["review_dir"]
    cfg["stories_dir"] = ROOT / cfg["stories_dir"]
    cfg["scripts_dir"] = ROOT / cfg["scripts_dir"]
    cfg["footage"] = [ROOT / p for p in cfg["footage"]]
    cfg["music"]["paths"] = [ROOT / p for p in cfg["music"]["paths"]]
    return cfg


def story_dir(cfg, story_id):
    d = cfg["work_dir"] / story_id
    if not d.exists():
        raise SystemExit(f"no story '{story_id}' in {cfg['work_dir']}")
    return d


def read_json(path):
    return json.loads(Path(path).read_text())


def write_json(path, data):
    Path(path).write_text(json.dumps(data, indent=2, ensure_ascii=False))
