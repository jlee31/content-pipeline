"""Which LLM drives the headless `claude -p` agents (auto, automemes, leet, storydesk drafts).

`claude` = your Claude Code login (default). `openrouter` = the same Claude Code agent, pointed at OpenRouter's
Anthropic-compatible endpoint with OPENROUTER_API_KEY from .env and billed per token there.
A choice is `claude`, `openrouter`, or either with a model: `openrouter:moonshotai/kimi-k3`, `claude:claude-opus-5-5`.
Precedence: `--llm` on a run > the app-wide switch (work/llm.txt, set by Storydesk's LLM button or `llm <choice>`)
> config.yaml `agents:` per task > agents.provider > claude. Claude is the default; OpenRouter is the backup."""
import os

TASKS = ("auto", "automemes", "leet", "draft")
OPENROUTER_URL = "https://openrouter.ai/api"  # no /v1: Claude Code appends /v1/messages itself
# Routing vars Claude Code reads. Cleared first so a stray export never decides where a run goes.
ROUTING = ("ANTHROPIC_BASE_URL", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_MODEL", "ANTHROPIC_SMALL_FAST_MODEL",
           "ANTHROPIC_DEFAULT_OPUS_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL",
           "CLAUDE_CODE_SUBAGENT_MODEL", "CLAUDE_CODE_MAX_OUTPUT_TOKENS")


def switch_path(cfg):
    return cfg["work_dir"] / "llm.txt"


def switch(cfg):
    """The app-wide switch ('' when unset: config decides)."""
    if "work_dir" not in cfg:
        return ""
    p = switch_path(cfg)
    return p.read_text().strip() if p.exists() else ""


def set_switch(cfg, value):
    """Flip every agent to `value` (claude | openrouter | openrouter:<model>); '' or 'config' clears it."""
    p = switch_path(cfg)
    if value in ("", "config"):
        p.unlink(missing_ok=True)
        return ""
    choice(cfg, "auto", value)  # validates
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(value + "\n")
    return value


def choice(cfg, task, override=None):
    """-> (provider, model or None) for a task."""
    a = cfg.get("agents") or {}
    raw = str(override or switch(cfg) or a.get(task) or a.get("provider") or "claude").strip()
    provider, _, model = raw.partition(":")
    if provider not in ("claude", "openrouter"):
        raise SystemExit(f"unknown llm '{raw}': use claude, openrouter, or openrouter:<model>")
    if provider == "openrouter":
        model = model or (a.get("openrouter") or {}).get("model")
        if not model:
            raise SystemExit("openrouter: set agents.openrouter.model in config.yaml or pass --llm openrouter:<model>")
    else:  # older per-task claude model settings still apply
        model = model or (cfg.get(task) or {}).get("model") or (cfg.get("auto") or {}).get("model")
    return provider, model or None


def setup(cfg, task, override=None):
    """-> (extra `claude` args, set: env vars to add, unset: env vars to drop) for one run."""
    provider, model = choice(cfg, task, override)
    args = ["--model", model] if model else []
    if provider == "claude":
        return args, {}, list(ROUTING)
    key = os.getenv("OPENROUTER_API_KEY")
    if not key:
        raise SystemExit("openrouter: add OPENROUTER_API_KEY=<key> to .env (openrouter.ai/keys)")
    o = (cfg.get("agents") or {}).get("openrouter") or {}
    url = o.get("base_url") or OPENROUTER_URL
    env = {"ANTHROPIC_BASE_URL": url.rstrip("/"), "ANTHROPIC_AUTH_TOKEN": key, "ANTHROPIC_API_KEY": "",
           "ANTHROPIC_MODEL": model, "ANTHROPIC_SMALL_FAST_MODEL": model, "CLAUDE_CODE_SUBAGENT_MODEL": model,
           # OpenRouter reserves credit for the max reply size; Claude Code's 32k default fails on small balances
           "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(o.get("max_output_tokens", 16000)),
           **{f"ANTHROPIC_DEFAULT_{t}_MODEL": model for t in ("OPUS", "SONNET", "HAIKU")}}
    return args, env, [v for v in ROUTING if v not in env]


def env_for(cfg, task, override=None):
    """-> (extra `claude` args, full environment for subprocess)."""
    args, add, drop = setup(cfg, task, override)
    env = {k: v for k, v in os.environ.items() if k not in drop}
    env.update(add)
    return args, env


def label(cfg, task, override=None):
    provider, model = choice(cfg, task, override)
    return f"{provider}{f' ({model})' if model else ''}"
