import json
import subprocess

import pytest

from storypipe import db, flag_edit, projects
from storypipe.background import probe_duration


def test_flag_edit_uses_agent_plan_to_stage_review(tmp_path, clip_config, monkeypatch):
    cfg = clip_config
    cfg.update(root=tmp_path, projects_dir=tmp_path / "projects", work_dir=tmp_path / "work",
               review_dir=tmp_path / "review", memes_dir=tmp_path / "memes",
               posted_file=tmp_path / "posted.txt")
    project = projects.Project("test", "Test", "recording.mp4", "active", "2026-12-24",
                               cfg["projects_dir"] / "test")
    projects.write(project)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=s=320x180:r=30:d=7", "-c:v", "libx264", project.video], check=True)
    markers = [{"t": 0.5, "end": 3, "note": "timelapse"}, {"t": 5, "end": None, "note": "zoom out"}]
    (project.folder / "flags.json").write_text(json.dumps(markers))
    plan = {
        "title": "Flag montage", "fade": .15,
        "shots": [
            {"flag": 1, "start": .5, "end": 3, "seconds": .7, "center": [.5, .55],
             "zoom": [1, 1.2], "grade": "natural", "caption": "Driving to get Jasons grey sweatpants"},
            {"flag": 2, "start": 4.8, "end": 6.2, "seconds": 1.4, "center": [.48, .5],
             "zoom": [1.13, 1], "grade": "low-light"},
        ],
    }
    requests = []

    def ask(_cfg, task, prompt, images, _use):
        assert task == "automemes"
        assert "Keep the first caption verbatim" in prompt
        assert len(images) == 4 and all(path.is_file() for path in images)
        requests.append(prompt)
        if len(requests) == 1:
            return json.dumps({**plan, "shots": plan["shots"][1:]})
        return json.dumps(plan)

    monkeypatch.setattr(flag_edit.llm, "ask", ask)
    flag_edit.run(cfg, project.video, "Keep the first caption verbatim")
    item = "test-flag-edit"
    draft = project.folder / "memes" / f"{item}.md"
    master = project.folder / "cuts" / f"{item}.mp4"
    review = cfg["review_dir"] / f"{item}.mp4"
    assert len(requests) == 2
    assert draft.is_file() and master.read_bytes() == review.read_bytes()
    assert (cfg["review_dir"] / f"{item}.jpg").is_file()
    assert probe_duration(review) == pytest.approx(1.95, abs=.02)
    assert db.items(cfg)[0]["status"] == "rendered"


def test_timed_note_expands_only_its_flags_window():
    markers = [{"t": 161, "end": None, "note": "until 5:02"},
               {"t": 314, "end": 322, "note": ""}]
    assert flag_edit.windows(markers, 460, "") == {1: (101, 302), 2: (314, 322)}
    assert flag_edit.windows(markers, 460, "F1 ends at 5:09")[1] == (101, 309)
