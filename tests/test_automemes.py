import pytest
from subprocess import CompletedProcess

from storypipe import agent


def test_automemes_needs_a_scan(tmp_path):
    cfg = {"work_dir": tmp_path, "auto": {}}
    with pytest.raises(SystemExit, match="isn't scanned"):
        agent.memes(cfg, tmp_path / "rec.mov")


def test_automemes_runs_claude_with_the_meme_prompt(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[{"peak":10,"score":3.5}]}')
    seen = {}

    def fake_run(cmd, stdout, **kw):
        seen["cmd"] = cmd
        stdout.write("CLIP_SCORE: 10 84 Car flips over a barrier.\nRESULT: crash-pov 12.0s\n")
        stdout.flush()
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    results = agent.memes({"work_dir": tmp_path, "auto": {}}, tmp_path / "rec.mov")
    assert results == [("RESULT", "crash-pov 12.0s")]
    prompt = seen["cmd"][2]
    assert "rec.mov" in prompt and "work/scan/rec.json" in prompt
    assert "Surprise / Unexpectedness | 40" in prompt and "score_signals" in prompt
    assert '"clip_score": 84' in (tmp_path / "scan" / "rec.json").read_text()
    assert "Bash(.venv/bin/python -m storypipe upload:*)" in seen["cmd"]  # denied: it never publishes


def test_automemes_on_codex_uses_exec_and_puts_the_limits_in_the_prompt(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[]}')
    seen = {}

    def fake_run(cmd, stdout, **kw):
        seen["cmd"] = cmd
        stdout.write("RESULT: crash-pov 12.0s\n")
        stdout.flush()
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    cfg = {"work_dir": tmp_path, "auto": {}, "agents": {"provider": "codex"}}
    assert agent.memes(cfg, tmp_path / "rec.mov") == [("RESULT", "crash-pov 12.0s")]
    cmd = seen["cmd"]
    assert cmd[:2] == ["codex", "exec"] and "workspace-write" in cmd
    assert "Never run: .venv/bin/python -m storypipe upload" in cmd[-1] and "Do not create or modify: content/reddit/scripts/**" in cmd[-1]
