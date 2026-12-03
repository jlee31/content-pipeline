import pytest
from subprocess import CompletedProcess

from storypipe import agent, clip_review, scan


def test_automemes_needs_a_scan(tmp_path):
    cfg = {"work_dir": tmp_path, "auto": {}}
    with pytest.raises(SystemExit, match="isn't scanned"):
        agent.memes(cfg, tmp_path / "rec.mov")


def test_meme_revision_applies_valid_output_and_preserves_concurrent_edit(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "ROOT", tmp_path)
    drafts = tmp_path / "memes"
    drafts.mkdir()
    path = drafts / "test.md"
    original = "clip: test.mov\nstart: 0\nend: 10\n"
    path.write_text(original)
    cfg = {"memes_dir": drafts, "work_dir": tmp_path / "work"}
    current = original + "caption: unsaved wording\n"
    revised = original + "caption: new wording\n"
    seen = {}

    def fake_run(cmd, **kw):
        assert "read-only" in cmd
        assert "Duplicate the joke in the caption" in cmd[-1] and current in cmd[-1]
        if seen:
            path.write_text(original + "caption: edited during revision\n")
        seen["called"] = True
        return CompletedProcess(cmd, 0, "<meme-draft>\n" + revised + "</meme-draft>\n")

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    agent.revise_meme(cfg, "memes/test.md", "Duplicate the joke in the caption", current, "codex")
    assert path.read_text() == revised
    with pytest.raises(SystemExit, match="Draft changed during revision"):
        agent.revise_meme(cfg, "memes/test.md", "Duplicate the joke in the caption", current, "codex")
    assert path.read_text().endswith("caption: edited during revision\n")


def test_automemes_runs_claude_with_the_meme_prompt(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[{"peak":10,"score":3.5}]}')
    monkeypatch.setattr(scan, "scan", lambda *args: {})
    monkeypatch.setattr(clip_review, "review", lambda *args: {"moments": [{"peak": 10, "clip_score": 84}]})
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
    assert "qualify for automatic editing: 10" in prompt
    assert "Bash(.venv/bin/python -m storypipe upload:*)" in seen["cmd"]  # denied: it never publishes


def test_automemes_on_codex_uses_exec_and_puts_the_limits_in_the_prompt(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[]}')
    monkeypatch.setattr(scan, "scan", lambda *args: {})
    monkeypatch.setattr(clip_review, "review", lambda *args: {"moments": [{"peak": 10, "clip_score": 84}]})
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
