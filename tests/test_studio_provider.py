"""Real subprocess protocol against local stand-ins, with no network or login required."""
import json
from pathlib import Path
import sys

import pytest

from storypipe import llm, studio_rank, usage


@pytest.mark.parametrize("route", ["claude", "codex", "openrouter:test-model"])
def test_rank_and_hooks_over_provider_protocol(route, tmp_path, monkeypatch):
    folder = tmp_path / "bin"
    folder.mkdir()
    binary = folder / ("codex" if route == "codex" else "claude")
    binary.write_text("#!" + sys.executable + "\n" + """
import json,sys
from pathlib import Path
args = sys.argv[1:]
codex = args[0] == "exec"
if codex:
    assert "--sandbox" in args and "read-only" in args
else:
    assert args[0] == "-p"
prompt = args[-1] if codex else args[1]
assert "private-name.mov" not in prompt
material = json.loads(prompt.splitlines()[-1])
if "ratings" in prompt:
    values = [{"id": p["id"], "score": 50+p["id"], "why":"Sudden reversal"} for p in material]
    answer = {"ratings": values}
else:
    assert material == [{"speech": "Wait!", "visual": []}]
    answer = {"hooks":["Wait, which pedal?", "My first driving test", "Insurance is going up",
                       "Does that count as parking?", "I meant to do that"]}
if codex:
    Path(args[args.index("-o")+1]).write_text(json.dumps(answer))
    print(json.dumps({"type":"turn.completed","usage":{"input_tokens":5,"output_tokens":3}}))
else:
    print(json.dumps({"result":json.dumps(answer),"usage":{"input_tokens":5,"output_tokens":3}}))
""")
    binary.chmod(0o755)
    monkeypatch.setenv("PATH", str(folder))
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-only")
    cfg = {"work_dir":tmp_path, "agents":{"automemes":route}}
    picks = studio_rank.candidates([], 210, [], list(range(10, 200, 10)))
    assert len(picks) == 18
    for p in picks:
        p["file"] = "private-name.mov"
    ranked = studio_rank.rank(cfg, picks)
    assert [p["score"] for p in ranked] == list(range(67, 49, -1))
    hooks = studio_rank.hooks(cfg, [{"start":1, "end":3}], [(0, 1, 2, "Wait!")], [])
    assert len(hooks) == 5
    assert usage.summary(cfg)[0]["calls"] == 4
    assert llm.label(cfg, "automemes").startswith(route.split(":")[0])


def test_ranking_stays_with_provider_approved_on_first_batch(tmp_path, monkeypatch):
    cfg = {"work_dir":Path(tmp_path), "agents":{"automemes":"claude"}}
    observed = []
    def reply(cfg, task, prompt, **options):
        observed.append(llm.choice(cfg,task,options.get("use"))[0])
        assert options["fallback"] is False
        llm.set_switch(cfg, "codex")
        rows = json.loads(prompt.splitlines()[-1])
        return json.dumps({"ratings":[{"id":p["id"],"score":70,"why":"quick"} for p in rows]})
    monkeypatch.setattr(llm, "ask", reply)
    studio_rank.rank(cfg, studio_rank.candidates([], 200, [], list(range(10, 200, 10))))
    assert observed == ["claude"] * 3
