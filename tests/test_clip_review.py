import json
import subprocess

import pytest

from storypipe.clip_review import grade, review, save_review


def test_rubric_controls_selection_even_when_the_loudest_clip_loses(tmp_path):
    candidates = [dict(peak=t, start=t-4, end=t+4, score=signal)
                  for t, signal in [(10, 90), (20, 0), (30, 1)]]
    def verdict(t, scores, flag=False):
        return dict(peak=t, reason="Visible gameplay evidence", must_flag=flag, category="NPC", angle="Surprising reaction",
                    editing="Open on the reaction", confidence="High",
                    points=dict(zip(["entertainment", "surprise", "visual", "payoff", "shareability"], scores)))
    rows = [verdict(10, [0]*5), verdict(20, [15, 35, 12, 12, 8]), verdict(30, [2]*5, True)]
    reviewed = grade(candidates, rows)
    path = tmp_path / "scan.json"
    save_review(path, {"moments": candidates, "duration": 100}, reviewed, "test")
    picks = json.loads(path.read_text())["moments"]
    assert [(p["peak"], p["clip_score"]) for p in picks] == [(20, 82), (30, 10)]
    with pytest.raises(ValueError):
        grade(candidates, rows[:-1])
    rows[0]["points"]["surprise"] = 41
    with pytest.raises(ValueError):
        grade(candidates, rows)


def test_review_uses_claude_read_when_the_switch_says_codex(tmp_path, monkeypatch):
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    work = tmp_path / "work"
    work.mkdir()
    (work / "llm.txt").write_text("codex\n")
    cfg = {"work_dir": work, "agents": {"automemes": "codex", "provider": "codex"}}
    monkeypatch.setattr("storypipe.clip_review.flags.load", lambda *a, **k: [])
    monkeypatch.setattr("storypipe.clip_review.candidates", lambda *a, **k: [
        {"peak": 70, "start": 60, "end": 80, "sheet": str(tmp_path / "s.jpg")}])
    seen = {}

    def run(cmd, **kwargs):
        seen["cmd"] = cmd
        return subprocess.CompletedProcess(cmd, 1, "", "stopped")

    monkeypatch.setattr("storypipe.clip_review.subprocess.run", run)
    with pytest.raises(SystemExit, match="Rubric review failed"):
        review(cfg, video, {"moments": [], "duration": 100}, "codex")
    cmd = seen["cmd"]
    assert cmd[0] == "claude"
    assert cmd.index("--tools") < cmd.index("--allowedTools")
    assert cmd[cmd.index("--tools") + 1] == "Read"
    assert "--disallowedTools" not in cmd
