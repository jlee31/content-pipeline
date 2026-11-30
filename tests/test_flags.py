import json
import subprocess
from pathlib import Path

from storypipe import agent, flags, scan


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


def test_automemes_runs_on_flags_without_a_scan(tmp_path, monkeypatch):
    cfg = cfg_for(tmp_path)
    write(cfg, "rec", [{"t": 751.5, "end": None, "note": "cop car flips"}])
    seen = {}

    def fake_run(cmd, stdout, **kw):
        seen["cmd"] = cmd
        stdout.write("RESULT: cop-flip 12s\n")
        return subprocess.CompletedProcess(cmd, 0)
    monkeypatch.setattr(subprocess, "run", fake_run)
    agent.memes(cfg, Path("videos/gta6/rec.mov"))
    prompt = seen["cmd"][2]
    assert "12:31.5" in prompt and "cop car flips" in prompt and "ONLY the flagged" in prompt
    assert "already scanned" not in prompt


def test_cuts_flags_only(tmp_path, monkeypatch):
    cfg = cfg_for(tmp_path)
    video = tmp_path / "rec.mov"
    video.write_bytes(b"")
    write(cfg, "rec", [{"t": 100, "end": None}, {"t": 200, "end": 215}])
    made = []
    monkeypatch.setattr(scan, "cut", lambda f, s, e, dest: made.append((s, e, dest.name)))
    monkeypatch.setattr(scan, "scan", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no scan")))
    scan.cuts(cfg, video, only_flags=True)
    assert made == [(92.0, 104.0, "flag-01_1m32s.mp4"), (200.0, 215.0, "flag-02_3m20s.mp4")]


def test_clock_never_shows_sixty_seconds():
    from storypipe import flags
    assert flags.clock(119.97) == "2:00.0" and flags.clock(3599.96) == "1:00:00.0"
