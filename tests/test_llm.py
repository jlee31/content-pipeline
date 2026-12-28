import json
import subprocess

import pytest

from storypipe import llm


def test_default_is_claude_login_and_clears_routing(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://elsewhere")
    args, env = llm.env_for({}, "auto")
    assert args == [] and "ANTHROPIC_BASE_URL" not in env


def test_claude_keeps_old_model_setting():
    assert llm.setup({"auto": {"model": "claude-sonnet-5-5"}}, "auto")[0] == ["--model", "claude-sonnet-5-5"]


def test_openrouter_per_task_and_override(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    cfg = {"agents": {"provider": "claude", "leet": "openrouter", "openrouter": {"model": "z-ai/glm-5.3"}}}
    args, add, _ = llm.setup(cfg, "leet")
    assert args == ["--model", "z-ai/glm-5.3"]
    assert add["ANTHROPIC_BASE_URL"] == "https://openrouter.ai/api" and add["ANTHROPIC_AUTH_TOKEN"] == "k"
    assert add["ANTHROPIC_API_KEY"] == "" and add["ANTHROPIC_DEFAULT_HAIKU_MODEL"] == "z-ai/glm-5.3"
    assert llm.choice(cfg, "auto") == ("claude", None)
    assert llm.choice(cfg, "auto", "openrouter:moonshotai/kimi-k3") == ("openrouter", "moonshotai/kimi-k3")


def test_openrouter_needs_key_and_model(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    with pytest.raises(SystemExit, match="OPENROUTER_API_KEY"):
        llm.setup({"agents": {"openrouter": {"model": "m"}}}, "auto", "openrouter")
    with pytest.raises(SystemExit, match="model"):
        llm.setup({}, "auto", "openrouter")
    with pytest.raises(SystemExit, match="unknown llm"):
        llm.choice({}, "auto", "gpt")


def test_app_switch_overrides_config_but_not_the_flag(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    cfg = {"work_dir": tmp_path, "agents": {"provider": "claude", "openrouter": {"model": "z-ai/glm-5.3"}}}
    assert llm.choice(cfg, "auto") == ("claude", None)
    llm.set_switch(cfg, "openrouter")
    assert llm.choice(cfg, "leet") == ("openrouter", "z-ai/glm-5.3")
    assert llm.choice(cfg, "leet", "claude") == ("claude", None)
    llm.set_switch(cfg, "config")
    assert llm.switch(cfg) == "" and llm.choice(cfg, "auto") == ("claude", None)
    with pytest.raises(SystemExit):
        llm.set_switch(cfg, "gpt")


def test_codex_provider_and_launch(monkeypatch):
    cfg = {"agents": {"provider": "claude", "leet": "codex:gpt-5", "codex": {"model": "gpt-x"}}}
    assert llm.choice(cfg, "auto", "codex") == ("codex", "gpt-x")
    assert llm.choice(cfg, "leet") == ("codex", "gpt-5")
    cmd, env, cli = llm.launch(cfg, "leet", "do it", None, ["Read", "WebFetch(domain:leetcode.com)"],
                               ["Edit(config.yaml)", "WebSearch"])
    assert cli == "codex" and cmd[:2] == ["codex", "exec"] and "--model" in cmd and "gpt-5" in cmd
    assert "sandbox_workspace_write.network_access=true" in cmd
    assert cmd[-1].startswith("do it") and "Do not create or modify: config.yaml" in cmd[-1]
    cmd, _, cli = llm.launch({}, "auto", "p", None, ["Read"], ["Edit(config.yaml)"])
    assert cli == "claude" and cmd[:3] == ["claude", "-p", "p"] and "Edit(config.yaml)" in cmd


def test_openrouter_never_inherits_the_claude_session(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    for name in ("CLAUDECODE", "CLAUDE_CODE_OAUTH_TOKEN", "CLAUDE_CODE_CHILD_SESSION", "CLAUDE_AGENT_SDK_VERSION"):
        monkeypatch.setenv(name, "session")
    _, env = llm.env_for({}, "auto", "openrouter:some-model")
    assert "session" not in env.values() and env["ANTHROPIC_AUTH_TOKEN"] == "k"
    assert env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "16000"
    assert llm.env_for({}, "auto", "claude")[1]["CLAUDE_CODE_OAUTH_TOKEN"] == "session"   # Claude runs keep the login


def test_empty_deny_does_not_emit_disallowed_tools():
    cmd, _, cli = llm.launch({}, "automemes", "look", "claude", ("Read",), read_only=True)
    assert cli == "claude" and "--disallowedTools" not in cmd
    tools, allowed = cmd.index("--tools"), cmd.index("--allowedTools")
    assert tools < allowed and cmd[tools + 1] == "Read" and cmd[allowed + 1] == "Read"
    assert "Read" not in cmd[allowed + 2:]


def test_ask_runs_without_hooks_connectors_or_project_notes(tmp_path, monkeypatch):
    calls = []

    def run(cmd, **kwargs):
        calls.append(cmd)
        assert kwargs["env"]["CLAUDE_CODE_DISABLE_CLAUDE_MDS"] == "1"
        reply = {"type": "result", "result": "[1]", "usage": {"input_tokens": 1, "output_tokens": 1}}
        return subprocess.CompletedProcess(cmd, 0, json.dumps(reply), "")

    monkeypatch.setattr(llm.subprocess, "run", run)
    assert llm.ask({"work_dir": tmp_path}, "automemes", "score", (), "claude") == "[1]"
    cmd, = calls
    assert json.loads(cmd[cmd.index("--settings") + 1]) == {"disableAllHooks": True} and "--strict-mcp-config" in cmd


def test_deny_list_is_last_and_does_not_swallow_tools_or_model():
    cfg = {"auto": {"model": "claude-sonnet-5-5"}}
    cmd, _, cli = llm.launch(cfg, "auto", "p", None, ("Read",), ("Edit(config.yaml)",), read_only=True)
    assert cli == "claude"
    model, tools, allowed, denied = (cmd.index(flag) for flag in
                                     ("--model", "--tools", "--allowedTools", "--disallowedTools"))
    assert cmd[model + 1] == "claude-sonnet-5-5" and cmd[tools + 1] == "Read"
    assert model < tools < allowed < denied
    assert cmd[denied + 1:] == ["Edit(config.yaml)"]


def test_usage_limit_retries_openrouter_once_and_stops_there(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    calls = []

    def run(cmd, **kwargs):
        calls.append((cmd, kwargs["env"].get("ANTHROPIC_BASE_URL")))
        if len(calls) == 1:
            return subprocess.CompletedProcess(cmd, 1, "", "You've hit your usage limit")
        return subprocess.CompletedProcess(cmd, 1, "", "You've hit your usage limit")

    monkeypatch.setattr(llm.subprocess, "run", run)
    cfg = {"agents": {"provider": "claude", "openrouter": {"model": "text-model", "vision": "vision-model"}}}
    result = llm.run(cfg, "automemes", "score", None, ("Read",), read_only=True, vision=True)
    assert result.returncode == 1 and len(calls) == 2
    assert calls[0][1] is None and calls[0][0][calls[0][0].index("--tools") + 1] == "Read"
    assert calls[1][1] == "https://openrouter.ai/api"
    assert calls[1][0][calls[1][0].index("--model") + 1] == "vision-model"
    calls.clear()
    llm.run(cfg, "automemes", "score", "openrouter", ("Read",), read_only=True, vision=True)
    assert len(calls) == 1 and calls[0][0][calls[0][0].index("--model") + 1] == "vision-model"


@pytest.mark.parametrize(("use", "images", "expected"), [
    ("openrouter", ["sheet.jpg"], "vision-model"),
    ("openrouter:text-model", ["sheet.jpg"], "vision-model"),
    ("openrouter:custom-model", ["sheet.jpg"], "custom-model"),
    ("openrouter", [], "text-model"),
])
def test_ask_uses_the_configured_vision_model_for_default_image_calls(monkeypatch, use, images, expected):
    cfg = {"agents": {"openrouter": {"model": "text-model", "vision": "vision-model"}}}
    monkeypatch.setattr(llm, "_ask", lambda cfg, task, prompt, images, use, **kw: llm.choice(cfg, task, use)[1])
    assert llm.ask(cfg, "automemes", "review", images, use) == expected


def test_other_failures_do_not_fall_back(monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "k")
    calls = []
    monkeypatch.setattr(llm.subprocess, "run", lambda cmd, **kwargs: calls.append(cmd) or subprocess.CompletedProcess(cmd, 1, "", "boom"))
    cfg = {"agents": {"openrouter": {"model": "text-model", "vision": "vision-model"}}}
    llm.run(cfg, "automemes", "score", "claude", ("Read",), read_only=True, vision=True)
    assert len(calls) == 1


def test_allowed_tools_omitted_when_allow_is_empty():
    cmd, _, _ = llm.launch({}, "auto", "p", "claude", (), ("WebSearch",))
    assert "--allowedTools" not in cmd and "--tools" not in cmd
    assert cmd[cmd.index("--disallowedTools") + 1:] == ["WebSearch"]
