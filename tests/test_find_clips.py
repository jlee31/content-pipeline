import json
import subprocess
from pathlib import Path

import pytest

from storypipe import find_clips, scan


def test_windows_cover_the_recording_without_a_tiny_tail():
    assert find_clips.windows(250) == [(0, 120), (120, 240), (240, 250)]
    assert find_clips.windows(0.2) == []


def test_match_must_fall_inside_the_sheet_it_came_from():
    bounds = [(0, 120), (120, 240)]
    assert find_clips.clip_match({"start": 900, "end": 990, "reason": "elsewhere"}, bounds) is None
    kept = find_clips.clip_match({"start": -4, "end": 40, "reason": "diving"}, bounds)
    assert kept == {"start": 0, "end": 40, "reason": "diving"}


def test_neighboring_sheets_join_into_one_activity():
    merged = find_clips.merge_matches([
        {"start": 0, "end": 120, "reason": "underwater"},
        {"start": 120, "end": 240, "reason": "still searching"},
        {"start": 400, "end": 430, "reason": "back on the road"},
    ])
    assert [(m["start"], m["end"]) for m in merged] == [(0, 240), (400, 430)]
    assert "still searching" in merged[0]["reason"]


def test_search_keeps_a_long_activity_and_reuses_it(tmp_path, monkeypatch):
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    cfg = {"work_dir": tmp_path / "work"}
    monkeypatch.setattr(find_clips, "probe_duration", lambda p: 300)

    def sheet(video, start, end, dest, n=8):
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"jpg")
        return dest

    monkeypatch.setattr(scan, "contact_sheet", sheet)
    replies = iter([
        json.dumps([
            {"start": 0, "end": 120, "reason": "underwater search"},
            {"start": 120, "end": 240, "reason": "still searching the seabed"},
        ]),
        json.dumps({"start": 8, "end": 236, "reason": "the whole search until the package"}),
    ])
    prompts = []

    def run(cmd, **kwargs):
        prompts.append(cmd[-1])
        return subprocess.CompletedProcess(cmd, 0, next(replies), "")

    monkeypatch.setattr(subprocess, "run", run)
    query = "timelapse of finding the cocaine under the sea"
    data = find_clips.find(cfg, video, query, "codex")
    assert [(m["start"], m["end"], m["reason"]) for m in data["matches"]] == [
        (8, 236, "the whole search until the package")]
    assert "cocaine" in prompts[0]
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(AssertionError("cached")))
    again = find_clips.find(cfg, video, query, "codex")
    assert again["matches"][0]["end"] == 236


def test_a_miss_is_saved_and_a_broken_review_is_reported(tmp_path, monkeypatch):
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    cfg = {"work_dir": tmp_path / "work"}
    monkeypatch.setattr(find_clips, "probe_duration", lambda p: 30)
    monkeypatch.setattr(scan, "contact_sheet", lambda *a, **k: Path(a[3]))
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(
        cmd, 0, '[{"start": 900, "end": 990, "reason": "not in this recording"}]', ""))
    data = find_clips.find(cfg, video, "a plane landing on the freeway", "codex")
    assert data["matches"] == []
    monkeypatch.setattr(subprocess, "run", lambda cmd, **k: subprocess.CompletedProcess(cmd, 1, "", "blind"))
    with pytest.raises(SystemExit, match="Clip search failed"):
        find_clips.find(cfg, video, "something else", "codex")
