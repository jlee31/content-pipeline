import json
from pathlib import Path

from storypipe import flags


def cfg_for(tmp_path):
    return {"work_dir": tmp_path / "work", "cuts_dir": tmp_path / "cuts", "footage": {}}


def write(cfg, stem, data):
    p = cfg["work_dir"] / "flags" / f"{stem}.json"
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data))


def test_load_cleans_and_sorts(tmp_path):
    cfg = cfg_for(tmp_path)
    write(cfg, "rec", [{"t": 90, "end": 80, "note": " flip "}, {"t": 10, "end": 22}, {"bad": 1}])
    assert flags.load(cfg, "videos/gta6/rec.mov") == [
        {"t": 10.0, "end": 22.0, "note": ""}, {"t": 90.0, "end": None, "note": "flip"}]
    assert flags.window({"t": 5, "end": None}) == (0.0, 9.0)
    assert flags.window({"t": 10, "end": 22}) == (10, 22)
