import json
import subprocess

import pytest

from storypipe.clip_review import grade, loads_review, review, save_review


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


def test_grade_rejects_a_duplicated_peak_and_accepts_a_string_peak():
    candidates = [dict(peak=t, start=t - 4, end=t + 4) for t in (10, 20)]
    def row(peak):
        return dict(peak=peak, reason="Visible gameplay evidence", must_flag=False,
                    points={"entertainment": 0, "surprise": 0, "visual": 0, "payoff": 0, "shareability": 0})
    rows = [row(10), row("20")]
    assert [m["peak"] for m in grade(candidates, rows)] == [10, 20]
    with pytest.raises(ValueError, match="Expected peaks"):
        grade(candidates, [row(10), row(10)])


def claude_json(text):
    """What `claude -p --output-format json` prints for a successful reply."""
    return json.dumps({"type": "result", "result": text, "usage": {"input_tokens": 1, "output_tokens": 1}})


def test_review_retries_once_when_a_peak_is_missing(tmp_path, monkeypatch):
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    work = tmp_path / "work"
    (work / "scan").mkdir(parents=True)
    (work / "llm.txt").write_text("claude\n")
    cfg = {"work_dir": work, "agents": {"automemes": "claude", "provider": "claude"}}
    monkeypatch.setattr("storypipe.clip_review.flags.load", lambda *a, **k: [])
    monkeypatch.setattr("storypipe.clip_review.candidates", lambda *a, **k: [
        {"peak": 70, "start": 60, "end": 80, "sheet": str(tmp_path / "s.jpg")}])
    calls = []
    row = {"peak": 70, "reason": "nothing landed", "must_flag": False,
           "points": {"entertainment": 0, "surprise": 0, "visual": 0, "payoff": 0, "shareability": 0}}

    def run(cmd, **kwargs):
        calls.append(cmd)
        body = json.dumps([dict(row, peak=1)]) if len(calls) == 1 else json.dumps([row])
        return subprocess.CompletedProcess(cmd, 0, claude_json(body), "")

    monkeypatch.setattr(subprocess, "run", run)
    data = review(cfg, video, {"moments": [], "duration": 100, "scan_candidates": []})
    assert len(calls) == 2
    assert calls[0][0] == "claude" and calls[1][0] == "claude"
    assert review(cfg, video, data) == data
    assert len(calls) == 2
    data = review(cfg, video, data, "claude:another-model")
    assert len(calls) == 3
    assert calls[-1][calls[-1].index("--model") + 1] == "another-model"
    video.write_bytes(b"new footage")
    review(cfg, video, data, "claude:another-model")
    assert len(calls) == 4


def test_loads_review_accepts_a_fenced_array_after_prose():
    raw = "Inspected all 8 sheets.\n\n```json\n[{\"peak\": 126}]\n```\nBottom line."
    assert loads_review(raw) == [{"peak": 126}]
    assert loads_review("[{\"peak\": 70}]") == [{"peak": 70}]


def test_review_keeps_codex_and_retries_a_usage_limit_on_openrouter(tmp_path, monkeypatch):
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    work = tmp_path / "work"
    (work / "scan").mkdir(parents=True)
    (work / "llm.txt").write_text("codex\n")
    cfg = {"work_dir": work, "agents": {
        "automemes": "codex", "provider": "codex",
        "openrouter": {"model": "text-model", "vision": "vision-model"}}}
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    monkeypatch.setattr("storypipe.clip_review.flags.load", lambda *a, **k: [])
    monkeypatch.setattr("storypipe.clip_review.candidates", lambda *a, **k: [
        {"peak": 70, "start": 60, "end": 80, "sheet": str(tmp_path / "s.jpg")}])
    calls = []
    row = {"peak": 70, "reason": "nothing landed", "must_flag": False,
           "points": {"entertainment": 0, "surprise": 0, "visual": 0, "payoff": 0, "shareability": 0}}

    def run(cmd, **kwargs):
        calls.append(cmd)
        if len(calls) == 1:
            return subprocess.CompletedProcess(cmd, 1, "", "You've hit your usage limit")
        return subprocess.CompletedProcess(cmd, 0, claude_json(json.dumps([row])), "")

    monkeypatch.setattr(subprocess, "run", run)
    review(cfg, video, {"moments": [], "duration": 100, "scan_candidates": []}, "codex")
    assert calls[0][0] == "codex"
    backup = calls[1]
    assert backup[0] == "claude"
    assert backup[backup.index("--model") + 1] == "vision-model"
    assert backup[backup.index("--tools") + 1] == "Read"
    assert "--disallowedTools" not in backup


def test_review_records_subprocess_error_for_failed_flag(tmp_path, monkeypatch):
    video = tmp_path / "rec.mov"
    video.touch()
    (tmp_path / "scan").mkdir()
    cfg = {"work_dir": tmp_path, "agents": {"automemes": "claude"}}

    def fail(*args):
        raise subprocess.SubprocessError("frame extraction failed")

    monkeypatch.setattr("storypipe.clip_review.flags.load", lambda *args: [{"t": 12}])
    monkeypatch.setattr("storypipe.flag_window.resolve", fail)
    monkeypatch.setattr("storypipe.clip_review.candidates", lambda *args: [])
    errors = {}
    review(cfg, video, {"moments": [], "duration": 100}, flag_errors=errors)
    assert errors == {12: "frame extraction failed"}
