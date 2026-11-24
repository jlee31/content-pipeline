import pytest

from storypipe import agent


def test_automemes_needs_a_scan(tmp_path):
    cfg = {"work_dir": tmp_path, "auto": {}}
    with pytest.raises(SystemExit, match="isn't scanned"):
        agent.memes(cfg, tmp_path / "rec.mov")


def test_automemes_runs_claude_with_the_meme_prompt(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text("{}")
    seen = {}

    def fake_run(cmd, stdout, **kw):
        seen["cmd"] = cmd
        stdout.write("RESULT: crash-pov 12.0s\n")
        stdout.flush()

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    results = agent.memes({"work_dir": tmp_path, "auto": {}}, tmp_path / "rec.mov")
    assert results == [("RESULT", "crash-pov 12.0s")]
    prompt = seen["cmd"][2]
    assert "rec.mov" in prompt and "work/scan/rec.json" in prompt
    assert "Bash(.venv/bin/python -m storypipe upload:*)" in seen["cmd"]  # denied: it never publishes
