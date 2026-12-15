import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from storypipe import llm, usage

FIX = Path(__file__).parent / "fixtures"


@pytest.mark.parametrize("provider", ["claude", "codex"])
def test_ask_with_real_reply_fixture(tmp_path, monkeypatch, provider):
    image = tmp_path / "sheet.jpg"
    def fake(cmd, **kw):
        if provider == "claude":
            assert cmd[2].endswith(f"Images, in order:\n1. {image}") and "--tools" in cmd
            raw = (FIX / "claude_reply.json").read_text()
        else:
            assert cmd[-1] == f"--image={image}" and cmd[-2].startswith("inspect")
            Path(cmd[cmd.index("-o")+1]).write_text("ok")
            raw = (FIX / "codex_reply.jsonl").read_text()
        return CompletedProcess(cmd, 0, raw, "")
    monkeypatch.setattr(llm.subprocess, "run", fake)
    cfg = {"work_dir": tmp_path}
    assert llm.ask(cfg, "automemes", "inspect", [image], provider).strip() == "ok"
    row, = usage.summary(cfg)
    assert row["calls"] == 1 and row["input"] > 0 and row["output"] > 0


def test_usage_unknown_and_window(tmp_path):
    cfg = {"work_dir": tmp_path}
    assert llm.claude_reply('{"result":"ok"}') == ("ok", None)
    assert llm.codex_reply("garbage", "ok") == ("ok", None)
    usage.record(cfg, "one", "claude", None, None, 1)
    path = tmp_path / "agent/usage.jsonl"
    row = json.loads(path.read_text())
    with path.open("a") as f:
        print(json.dumps(dict(row, at="2000-01-01T00:00:00+00:00")), file=f)
    assert usage.summary(cfg)[0]["calls"] == 1


def test_usage_command(tmp_path, monkeypatch, capsys):
    from storypipe import cli
    cfg = {"work_dir": tmp_path}
    monkeypatch.setattr(cli.config, "load", lambda: cfg)
    usage.record(cfg, "automemes", "codex", None, {"input":123}, 1)
    cli.main(["usage", "--days", "7"])
    output = capsys.readouterr().out
    assert "automemes" in output and "123" in output


def test_failed_call_records_null_usage(tmp_path, monkeypatch):
    cfg = {"work_dir": tmp_path}
    monkeypatch.setattr(llm.subprocess, "run", lambda *a, **kw: CompletedProcess([], 1, "", "offline"))
    with pytest.raises(SystemExit, match="offline"):
        llm.ask(cfg, "automemes", "inspect")
    assert usage.summary(cfg)[0]["calls"] == 1


def test_legacy_review_attribution_preserves_provider_choice(tmp_path, monkeypatch):
    cfg = {"work_dir": tmp_path, "agents": {"automemes": "claude"}}
    monkeypatch.setattr(llm.subprocess, "run", lambda *a, **kw: CompletedProcess([],0,'{"result":"ok"}',""))
    with usage.attribute_to("automemes-legacy"):
        llm.ask(cfg,"automemes","review")
    llm.ask(cfg,"automemes","scout")
    assert [r["task"] for r in usage.summary(cfg)] == ["automemes","automemes-legacy"]


def test_codex_sums_uncached_and_cached_across_turns():
    event = json.dumps({"type": "turn.completed", "usage":
                        {"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 2}})
    _, counts = llm.codex_reply(event + "\n" + event, "ok")
    assert counts == dict(input=12, cached=8, output=4, cost_usd=None)
