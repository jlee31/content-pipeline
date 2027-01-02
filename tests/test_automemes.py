import json
from pathlib import Path
import pytest
from subprocess import CompletedProcess

from storypipe import agent, clip_review, meme, scan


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


def _revise_with_reply(tmp_path, monkeypatch, files, reply):
    monkeypatch.setattr(agent, "ROOT", tmp_path)
    drafts = tmp_path / "memes"
    drafts.mkdir()
    for name, text in files.items():
        (drafts / name).write_text(text)
    monkeypatch.setattr(agent.subprocess, "run", lambda cmd, **kw: CompletedProcess(cmd, 0, reply))
    cfg = {"memes_dir": drafts, "work_dir": tmp_path / "work"}
    agent.revise_meme(cfg, "memes/" + next(iter(files)), "Move the guard clip first", None, "claude")
    return drafts


def test_meme_revision_accepts_text_around_the_draft(tmp_path, monkeypatch):
    revised = "clip: test.mov\nstart: 1\nend: 10\n"
    reply = f"I moved the start.\n\n<meme-draft>\n{revised}</meme-draft>\nDone.\n"
    drafts = _revise_with_reply(tmp_path, monkeypatch, {"test.md": "clip: test.mov\nstart: 0\nend: 10\n"}, reply)
    assert (drafts / "test.md").read_text() == revised


def test_meme_revision_reorders_a_compilation(tmp_path, monkeypatch):
    part = "clip: test.mov\nstart: 0\nend: 5\n"
    files = {"all.md": "parts: a, b\n" + part, "a.md": part, "b.md": part}
    revised = "parts: b, a\n" + part
    drafts = _revise_with_reply(tmp_path, monkeypatch, files, f"Moved b first.\n\n<meme-draft>\n{revised}</meme-draft>\n")
    assert (drafts / "all.md").read_text() == revised


def test_meme_revision_rejects_a_compilation_with_a_missing_part(tmp_path, monkeypatch):
    part = "clip: test.mov\nstart: 0\nend: 5\n"
    files = {"all.md": "parts: a, b\n" + part, "a.md": part, "b.md": part}
    with pytest.raises(SystemExit, match="Invalid revised draft"):
        _revise_with_reply(tmp_path, monkeypatch, files, f"<meme-draft>\nparts: b, nope\n{part}</meme-draft>\n")
    assert (tmp_path / "memes" / "all.md").read_text() == "parts: a, b\n" + part


def test_meme_revision_strips_noop_1x_ramps_instead_of_failing(tmp_path, monkeypatch):
    """AI often writes `20-28 1x` to 'reset' speed; that used to raise Invalid revised draft."""
    original = "clip: test.mov\nstart: 0\nend: 40\nramp: 2-4 0.5x, 20-28 2x\ncaption: before\n---\n"
    revised = "clip: test.mov\nstart: 0\nend: 40\nramp: 2-4 0.5x, 20-28 1x\ncaption: after\n---\n"
    drafts = _revise_with_reply(
        tmp_path, monkeypatch, {"test.md": original},
        f"<meme-draft>\n{revised}</meme-draft>\n",
    )
    saved = (drafts / "test.md").read_text()
    assert "ramp: 2-4 0.5x\n" in saved
    assert "1x" not in saved
    assert "caption: after" in saved


def test_meme_revision_drops_ramp_line_when_only_1x_remains(tmp_path, monkeypatch):
    original = "clip: test.mov\nstart: 0\nend: 40\nramp: 20-28 2x\ncaption: before\n---\n"
    revised = "clip: test.mov\nstart: 0\nend: 40\nramp: 20-28 1x\ncaption: after\n---\n"
    drafts = _revise_with_reply(
        tmp_path, monkeypatch, {"test.md": original},
        f"<meme-draft>\n{revised}</meme-draft>\n",
    )
    saved = (drafts / "test.md").read_text()
    assert "ramp:" not in saved
    assert "caption: after" in saved


def test_meme_revision_still_rejects_speeds_outside_range(tmp_path, monkeypatch):
    original = "clip: test.mov\nstart: 0\nend: 40\n---\n"
    revised = "clip: test.mov\nstart: 0\nend: 40\nramp: 2-4 10x\n---\n"
    with pytest.raises(SystemExit, match="Invalid revised draft"):
        _revise_with_reply(
            tmp_path, monkeypatch, {"test.md": original},
            f"<meme-draft>\n{revised}</meme-draft>\n",
        )
    assert (tmp_path / "memes" / "test.md").read_text() == original


def test_meme_revise_prompt_tells_model_to_omit_1x_ramps():
    import inspect
    source = inspect.getsource(agent.revise_meme)
    assert "Omit any\nnormal-speed (1x) segment from `ramp:`" in source
    assert "instead of writing `1x`" in source


def test_cli_accepts_meme_revise_flags_before_or_after_the_path(monkeypatch):
    """Storydesk used to put --notes/--draft before the path; plain parse_args dropped it."""
    from storypipe import cli

    seen = {}

    def fake_revise(cfg, source, notes, draft=None, use=None):
        seen.update(source=source, notes=notes, draft=draft)
        return 0

    monkeypatch.setattr(agent, "revise_meme", fake_revise)
    draft = "clip: x\nstart: 0\nend: 1\ncaption: hi\n---\n"
    for argv in (
        ["meme-revise", "--notes=n", f"--draft={draft}", "memes/a.md"],
        ["meme-revise", "memes/a.md", "--notes=n", f"--draft={draft}"],
    ):
        seen.clear()
        assert cli.main(argv) == 0
        assert seen == {"source": "memes/a.md", "notes": "n", "draft": draft}


def test_automemes_runs_claude_with_the_meme_prompt(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[{"peak":10,"score":3.5}]}')
    monkeypatch.setattr(scan, "scan", lambda *args: {})
    monkeypatch.setattr(clip_review, "review", lambda *args: {"moments": [{"peak": 10, "clip_score": 84}]})
    seen = {}

    def fake_run(cmd, stdout, **kw):
        seen["cmd"] = cmd
        stdout.write(json.dumps({"result": "RESULT: crash-pov 12.0s"}))
        stdout.flush()
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    results = agent.memes({"work_dir": tmp_path, "auto": {}}, tmp_path / "rec.mov")
    assert results == [("RESULT", "crash-pov 12.0s")]
    assert json.loads((tmp_path / "agent/usage.jsonl").read_text())["task"] == "automemes-legacy"
    prompt = seen["cmd"][2]
    assert "rec.mov" in prompt and str(tmp_path / "scan/rec.json") in prompt
    assert "editing floor for this run is 45" in prompt and "peak 10 score 84" in prompt
    assert "Bash(.venv/bin/python -m storypipe upload:*)" in seen["cmd"]  # denied: it never publishes


def test_automemes_on_codex_uses_exec_and_puts_the_limits_in_the_prompt(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[]}')
    monkeypatch.setattr(scan, "scan", lambda *args: {})
    monkeypatch.setattr(clip_review, "review", lambda *args: {"moments": [{"peak": 10, "clip_score": 84}]})
    seen = {}

    def fake_run(cmd, stdout, **kw):
        seen["cmd"] = cmd
        Path(cmd[cmd.index("-o") + 1]).write_text("RESULT: crash-pov 12.0s")
        stdout.write('{"type":"turn.completed","usage":{"input_tokens":20,"output_tokens":5}}\n')
        stdout.flush()
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    cfg = {"work_dir": tmp_path, "auto": {}, "agents": {"provider": "codex"}}
    assert agent.memes(cfg, tmp_path / "rec.mov") == [("RESULT", "crash-pov 12.0s")]
    assert json.loads((tmp_path / "agent/usage.jsonl").read_text())["output"] == 5
    cmd = seen["cmd"]
    assert cmd[:2] == ["codex", "exec"] and "workspace-write" in cmd
    assert "Never run: .venv/bin/python -m storypipe upload" in cmd[-1] and "Do not create or modify: content/reddit/scripts/**" in cmd[-1]


def test_automemes_floor_keeps_low_scores_and_stamps_the_draft(tmp_path, monkeypatch):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[]}')
    drafts = tmp_path / "memes"
    drafts.mkdir()
    video = tmp_path / "rec.mov"
    moments = [
        {"peak": 10, "start": 0, "end": 30, "clip_score": 84, "clip_reason": "Car flips."},
        {"peak": 80, "start": 70, "end": 100, "clip_score": 22, "clip_reason": "Steady driving."},
    ]
    monkeypatch.setattr(scan, "scan", lambda *args: {})
    monkeypatch.setattr(clip_review, "review", lambda *args: {"moments": moments})
    seen = {}

    def fake_run(cmd, stdout, **kw):
        seen["prompt"] = cmd[-1] if cmd[0] == "codex" else cmd[2]
        (drafts / "slow.md").write_text("clip: rec.mov\nstart: 1:15\nend: 1:30\ncaption: me just driving\n")
        (drafts / "other.md").write_text("clip: somewhere-else.mov\nstart: 75\nend: 90\ncaption: no\n")
        stdout.write(json.dumps({"type": "result", "result": "RESULT: slow 15s",
                                 "usage": {"input_tokens": 1, "output_tokens": 1}}))
        stdout.flush()
        return CompletedProcess(cmd, 0)

    monkeypatch.setattr(agent.subprocess, "run", fake_run)
    cfg = {"work_dir": tmp_path, "auto": {}, "memes_dir": drafts, "memes": {"min_score": 70}}
    assert agent.memes(cfg, video, min_score=0) == [("RESULT", "slow 15s")]
    assert "editing floor for this run is 0" in seen["prompt"]
    assert "peak 80 score 22" in seen["prompt"] and "Do not skip a listed peak" in seen["prompt"]
    assert "score: 22" in (drafts / "slow.md").read_text()
    assert "score:" not in (drafts / "other.md").read_text()

    monkeypatch.setattr(clip_review, "review", lambda *args: {"moments": [moments[1]]})

    def refuse_run(*args, **kwargs):
        raise AssertionError("below the floor should not launch an agent")

    monkeypatch.setattr(agent.subprocess, "run", refuse_run)
    assert agent.memes(cfg, video) == [("SKIPPED", "No reviewed clips scored 70 or higher.")]


def test_finish_memes_saves_a_tightened_draft_and_retries_a_bad_one(tmp_path, monkeypatch):
    monkeypatch.setattr(agent, "ROOT", tmp_path)
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    memes = tmp_path / "memes"
    memes.mkdir()
    (tmp_path / "assets/soundeffects").mkdir(parents=True)
    (tmp_path / "assets/soundeffects/vine-boom.mp3").write_bytes(b"1")
    (tmp_path / "assets/reactions").mkdir(parents=True)
    (tmp_path / "assets/reactions/this-is-fine.gif").write_bytes(b"1")
    (tmp_path / "rec.mov").write_bytes(b"")
    good = memes / "rec-10.md"
    bad = memes / "rec-80.md"
    original = "clip: rec.mov\nstart: 0\nend: 30\nscore: 40\ncaption:\n---\n"
    good.write_text(original)
    bad.write_text("clip: rec.mov\nstart: 70\nend: 100\nscore: 22\ncaption:\n---\n")
    scan = tmp_path / "scan"
    scan.mkdir()
    (scan / "rec.json").write_text(json.dumps({"moments": [
        {"peak": 20, "start": 0, "end": 30, "clip_score": 40, "clip_reason": "Bike hits a truck.", "editing": "Land on the impact."},
        {"peak": 80, "start": 70, "end": 100, "clip_score": 22, "clip_reason": "Menu.", "editing": "Skip the menu."},
    ]}))
    finished = (
        "clip: rec.mov\nstart: 16\nend: 28\nscore: 40\ncaption: bro the truck had the right of way\n"
        "youtube_title: Never cut off a truck in GTA 6 😳\ntitle_pattern: curiosity-warning\n---\n"
        "6 | sfx:vine-boom.mp3\n5 | reaction:this-is-fine.gif\n"
    )
    calls = {"n": 0}

    def fake_run(cfg, task, prompt, *args, **kw):
        calls["n"] += 1
        assert kw.get("read_only") is True
        assert "## curiosity-warning" in prompt and "## character-moment" in prompt and "## event-hook" in prompt
        assert "vine-boom.mp3" in prompt and "this-is-fine.gif" in prompt
        if calls["n"] == 1:
            assert "Bike hits a truck" in prompt and "Menu." in prompt
            stdout = f'<meme-draft path="memes/rec-10.md">\n{finished}</meme-draft>\n'
        else:
            assert "rec-80.md" in prompt and "rec-10.md" not in prompt
            stdout = (
                '<meme-draft path="memes/rec-80.md">\n'
                "clip: rec.mov\nstart: 0\nend: 30\nscore: 22\ncaption: still the whole window\n---\n"
                "1 | sfx:vine-boom.mp3\n1 | reaction:this-is-fine.gif\n"
                "</meme-draft>\n"
            )
        return CompletedProcess([], 0, stdout=stdout, stderr="")

    monkeypatch.setattr(agent.llm, "run", fake_run)
    summary = agent.finish_memes({"work_dir": tmp_path, "memes_dir": memes, "auto": {}}, tmp_path / "rec.mov")
    assert summary == ["  ok   rec-10", "  SKIP rec-80"]
    assert "caption: bro the truck had the right of way" in good.read_text()
    assert "score: 40" in good.read_text()
    assert "youtube_title: Never cut off a truck in GTA 6 😳" in good.read_text()
    assert bad.read_text() == "clip: rec.mov\nstart: 70\nend: 100\nscore: 22\ncaption:\n---\n"
    assert calls["n"] == 2


def test_min_score_rejects_values_outside_0_to_100(tmp_path):
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan" / "rec.json").write_text('{"moments":[]}')
    cfg = {"work_dir": tmp_path, "auto": {}}
    with pytest.raises(SystemExit, match="0 to 100"):
        agent.memes(cfg, tmp_path / "rec.mov", min_score=101)


def test_memes_prompt_points_at_the_caption_menu():
    from storypipe import agent
    prompt = agent.MEMES_PROMPT
    assert "docs/guides/CAPTIONS.md" in prompt
    assert "format:" in prompt
    assert "does not describe what happened" in prompt
    assert "me when" not in prompt


@pytest.mark.parametrize("draft", [False, True])
def test_scout_routing(tmp_path, monkeypatch, draft):
    from storypipe import scout
    cfg = {"work_dir": tmp_path, "agents": {"automemes_mode": "scout" if draft else "legacy"}}
    (tmp_path / "scan").mkdir()
    (tmp_path / "scan/rec.json").touch()
    def pick(cfg, video, use, only_flags, floor):
        assert floor == 0
        return [("RESULT", "ok")]
    monkeypatch.setattr(scout, "drafts" if draft else "run", pick)
    assert agent.memes(cfg, tmp_path / "rec.mov", drafts_only=draft, min_score=0,
                       mode=None if draft else "scout") == [("RESULT","ok")]


def test_scout_usage_attribution(tmp_path,monkeypatch):
    from storypipe import scout, usage
    cfg = {"work_dir":tmp_path}
    (tmp_path / "scan").mkdir()
    scan.scan_path(cfg,tmp_path / "rec.mov").touch()
    def ask(cfg,task,*args):
        usage.record(cfg,task,"claude",None,None,0)
    def pick(cfg,*args):
        scout.llm.ask(cfg,"automemes","review")
        return []
    monkeypatch.setattr(scout.llm,"ask",ask)
    monkeypatch.setattr(scout,"run",pick)
    agent.memes(cfg,tmp_path / "rec.mov",mode="scout")
    assert usage.summary(cfg)[0]["task"] == "automemes-scout"


@pytest.mark.parametrize("legacy",[False,True])
@pytest.mark.parametrize("raw,reason,count",[
    ("bad output","not JSON",None),
    ('{"subtype":"error_max_turns","usage":{"input_tokens":12,"output_tokens":2}}',"error_max_turns",12),
])
def test_claude_missing_result_logs_raw_and_usage(tmp_path,monkeypatch,legacy,raw,reason,count):
    cfg = {"work_dir":tmp_path}
    (tmp_path / "scan").mkdir()
    scan.scan_path(cfg,tmp_path / "rec.mov").touch()
    monkeypatch.setattr(scan,"scan",lambda *a: {})
    monkeypatch.setattr(clip_review,"review",lambda *a: {"moments":[dict(peak=1,clip_score=80)]})
    def fake(cmd,stdout=None,**kwargs):
        if stdout:
            stdout.write(raw)
        return CompletedProcess(cmd,0,raw,"")
    monkeypatch.setattr(agent.subprocess,"run",fake)
    with pytest.raises(SystemExit) as err:
        if legacy:
            agent.memes(cfg,tmp_path / "rec.mov")
        else:
            agent.llm.ask(cfg,"automemes","review")
    msg = str(err.value)
    assert f"Claude returned no result ({reason}); see " in msg
    assert raw in Path(msg.split("; see ")[-1]).read_text()
    assert json.loads((tmp_path / "agent/usage.jsonl").read_text())["input"] == count


def test_codex_reports_earlier_results_and_saves_both_logs(tmp_path,monkeypatch):
    cfg = {"work_dir":tmp_path}
    (tmp_path / "scan").mkdir()
    scan.scan_path(cfg,tmp_path / "rec.mov").touch()
    monkeypatch.setattr(scan,"scan",lambda *a: {})
    monkeypatch.setattr(clip_review,"review",lambda *a: {"moments":[dict(peak=1,clip_score=80)]})
    items = [dict(type="agent_message",text="RESULT: first"),
             dict(type="command_execution",command="peek rec",aggregated_output="frames ready",exit_code=0),
             dict(type="agent_message",text="SKIPPED: empty")]
    raw = "".join(json.dumps(dict(type="item.completed",item=i))+"\n" for i in items)
    def fake(cmd,stdout,**kwargs):
        stdout.write(raw)
        Path(cmd[cmd.index("-o")+1]).write_text("RESULT: first\nRESULT: last")
        return CompletedProcess(cmd,0)
    monkeypatch.setattr(agent.subprocess,"run",fake)
    assert agent.memes(cfg,tmp_path / "rec.mov","codex") == [("RESULT","first"),("SKIPPED","empty"),("RESULT","last")]
    assert (tmp_path / "agent/memes-rec.jsonl").read_text() == raw
    log = (tmp_path / "agent/memes-rec.log").read_text()
    assert all(t in log for t in ("RESULT: first","peek rec","frames ready","RESULT: last"))
    assert "item.completed" not in log
