"""Which LLM drives the headless agents (auto, automemes, leet, storydesk drafts).

`claude` = your Claude Code login (default, `claude -p`). `codex` = your Codex CLI login (`codex exec`); it reads
AGENTS.md the way Claude reads CLAUDE.md (which just imports AGENTS.md). `openrouter` = the same Claude Code agent, pointed at OpenRouter's
Anthropic-compatible endpoint with OPENROUTER_API_KEY from .env and billed per token there.
A choice is `claude`, `codex`, `openrouter`, or any with a model: `openrouter:moonshotai/kimi-k3`, `claude:claude-opus-5-5`, `codex:gpt-5`.
Precedence: `--llm` on a run > the app-wide switch (work/llm.txt, set by Storydesk's LLM button or `llm <choice>`)
> config.yaml `agents:` per task > agents.provider > claude.
Each checkout picks its primary in work/llm.txt (not committed): Claude on this machine, Codex on the other.
OpenRouter is the backup for either login when that usage limit is reached."""
import json
import os
import re
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory

from storypipe import usage
from storypipe.config import ROOT

PROVIDERS = ("claude", "codex", "openrouter")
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
    if provider not in PROVIDERS:
        raise SystemExit(f"unknown llm '{raw}': use claude, codex, openrouter, or <provider>:<model>")
    if provider == "openrouter":
        model = model or (a.get("openrouter") or {}).get("model")
        if not model:
            raise SystemExit("openrouter: set agents.openrouter.model in config.yaml or pass --llm openrouter:<model>")
    elif provider == "codex":
        model = model or (a.get("codex") or {}).get("model")
    else:  # older per-task claude model settings still apply
        model = model or (cfg.get(task) or {}).get("model") or (cfg.get("auto") or {}).get("model")
    return provider, model or None


def setup(cfg, task, override=None):
    """-> (extra CLI args, set: env vars to add, unset: env vars to drop) for one run."""
    provider, model = choice(cfg, task, override)
    args = ["--model", model] if model else []
    if provider == "codex":  # codex takes no routing env; launch() builds its command line
        return args, {}, []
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
    if "ANTHROPIC_AUTH_TOKEN" in add:
        # Started from inside a Claude Code session, the child takes that session's Claude login over our key and
        # would send it to OpenRouter. Without the session's variables it uses only what we set.
        env = {k: v for k, v in env.items() if k != "CLAUDECODE" and not k.startswith(("CLAUDE_CODE_", "CLAUDE_AGENT_"))}
    env.update(add)
    return args, env


def cli(cfg, task, override=None):
    """The CLI that runs this task: `codex` for Codex, else `claude` (OpenRouter runs through Claude Code)."""
    return "codex" if choice(cfg, task, override)[0] == "codex" else "claude"


def label(cfg, task, override=None):
    provider, model = choice(cfg, task, override)
    return f"{provider}{f' ({model})' if model else ''}"


def guard(deny):
    """Claude enforces --disallowedTools itself; Codex has no per-path rules, so the same list becomes
    instructions appended to its prompt (the workspace-write sandbox still keeps it inside the project)."""
    lines = []
    for d in deny:
        edit = re.fullmatch(r"Edit\((.+)\)", d)
        cmd = re.fullmatch(r"Bash\((.+?)(?::\*)?\)", d)
        if edit:
            lines.append(f"- Do not create or modify: {edit.group(1)}")
        elif cmd:
            lines.append(f"- Never run: {cmd.group(1)}")
        elif d in ("WebSearch", "WebFetch"):
            lines.append("- Do not browse the web")
    return ("\n\nHard limits (never break these):\n" + "\n".join(lines)) if lines else ""


def launch(cfg, task, prompt, override=None, allow=(), deny=(), extra_deny=(), *, read_only=False, json_out=False, last_file=None):
    """-> (command, environment, cli name) for one headless agent run in the project root.
    Claude: `claude -p`. `--allowedTools` and `--disallowedTools` are variadic and consume every
    following token, so `--tools` and `--model` come first, an empty list is omitted, and a deny
    list is last. Codex: `codex exec` in the workspace-write sandbox (network only when the task
    needs WebFetch), deny list given as instructions."""
    provider, model = choice(cfg, task, override)
    deny = [*deny, *extra_deny]
    if provider == "codex":
        sandbox = "read-only" if read_only else "workspace-write"
        cmd = ["codex", "exec", "--color", "never", "--sandbox", sandbox, "-C", str(ROOT)]
        if any(a.startswith("WebFetch") for a in allow):
            cmd += ["-c", "sandbox_workspace_write.network_access=true"]
        if model:
            cmd += ["--model", model]
        if json_out:
            cmd += ["--json", "-o", str(last_file)]
        return cmd + [prompt + guard(deny)], dict(os.environ), "codex"
    extra, env = env_for(cfg, task, override)
    # `--tools` enables the named tools. It has to precede the variadic lists or an empty
    # `--disallowedTools` swallows it and Read is present but not enabled.
    cmd = ["claude", "-p", prompt, "--output-format", "json" if json_out else "text", "--permission-mode", "acceptEdits", *extra]
    if read_only:
        cmd += ["--tools", ",".join(allow)]
    if allow:
        cmd += ["--allowedTools", *allow]
    if deny:
        cmd += ["--disallowedTools", *deny]
    return cmd, env, "claude"


# A story that mentions a "rate limit" must not count. Only the CLI's own limit report, and only on failure.
_LIMIT = re.compile(
    r"usage limit|rate limit|hit your (?:session |weekly |5-hour )?limit|you'?ve hit your|"
    r"too many requests|out of (?:extra )?usage|\b429\b",
    re.I)


def exhausted(text):
    """True when Claude or Codex reported that the login's usage limit was reached."""
    return bool(_LIMIT.search(text or ""))


def backup_model(cfg, *, vision=False):
    """OpenRouter model for a retry. Sheet review uses the vision model; the text model cannot see frames."""
    route = (cfg.get("agents") or {}).get("openrouter") or {}
    model = (route.get("vision") if vision else None) or route.get("model")
    if not model:
        raise SystemExit("openrouter: set agents.openrouter.model in config.yaml or pass --llm openrouter:<model>")
    return f"openrouter:{model}"


def vision_route(cfg, task, use):
    """Replace the OpenRouter text default with its configured image model."""
    provider, model = choice(cfg, task, use)
    if provider == "openrouter":
        route = (cfg.get("agents") or {}).get("openrouter") or {}
        if model == route.get("model") and route.get("vision"):
            return f"openrouter:{route['vision']}"
    return use


def run(cfg, task, prompt, override=None, allow=(), deny=(), extra_deny=(), *,
        read_only=False, vision=False, timeout=None):
    """Run one agent. If Claude or Codex exits because its usage limit was reached, retry the same prompt
    once on OpenRouter. An explicit OpenRouter choice is not retried."""
    if vision:
        override = vision_route(cfg, task, override)
    provider, _ = choice(cfg, task, override)

    def once(use):
        cmd, env, which = launch(cfg, task, prompt, use, allow, deny, extra_deny, read_only=read_only)
        try:
            return subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True, timeout=timeout)
        except FileNotFoundError:
            raise missing(which) from None

    result = once(override)
    blob = f"{result.stderr or ''}\n{result.stdout or ''}"
    if provider != "openrouter" and result.returncode and exhausted(blob):
        backup = backup_model(cfg, vision=vision)
        print(f"{provider} usage limit; retrying on {label(cfg, task, backup)}", flush=True)
        result = once(backup)
    return result


def missing(cli):
    return SystemExit(f"`{cli}` CLI not found; install {'Codex' if cli == 'codex' else 'Claude Code'} and log in first")


def token_count(value):
    if type(value) is not int or value < 0:
        raise ValueError("invalid token count")
    return value


class ClaudeReplyError(SystemExit):
    def __init__(self, message, counts=None):
        super().__init__(message)
        self.counts = counts


def claude_reply(stdout):
    try:
        reply = json.loads(stdout)
    except ValueError:
        raise ClaudeReplyError("Claude returned no result (not JSON)") from None
    if not isinstance(reply, dict):
        raise ClaudeReplyError("Claude returned no result (unexpected JSON)")
    try:
        u = reply["usage"]
        counts = dict(input=token_count(u.get("input_tokens")) + token_count(u.get("cache_creation_input_tokens", 0)),
                      cached=token_count(u.get("cache_read_input_tokens", 0)),
                      output=token_count(u.get("output_tokens")), cost_usd=reply.get("total_cost_usd"))
    except (ValueError, KeyError, AttributeError, TypeError):
        counts = None
    result = reply.get("result")
    if not isinstance(result, str) or not result.strip():
        raise ClaudeReplyError(f"Claude returned no result ({reply.get('subtype') or 'unknown subtype'})", counts)
    if reply.get("is_error"):
        raise ClaudeReplyError(f"Claude call failed: {result}", counts)
    return result, counts


def codex_events(jsonl):
    for line in jsonl.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            yield event


def codex_transcript(jsonl, last):
    messages, transcript = [], []
    for event in codex_events(jsonl):
        item = event.get("item")
        if event.get("type") != "item.completed" or not isinstance(item, dict):
            continue
        if item.get("type") == "agent_message" and isinstance(item.get("text"), str):
            messages.append(item["text"])
            transcript.append(item["text"])
        elif item.get("type") == "command_execution":
            transcript.append(f"$ {item.get('command', '')}\n{item.get('aggregated_output') or ''}".rstrip())
    if last and last not in messages:
        messages.append(last)
        transcript.append(last)
    return "\n\n".join(transcript), "\n".join(messages)


def codex_reply(jsonl, last_message):
    counts = dict(input=0, cached=0, output=0, cost_usd=None)
    found = False
    for event in codex_events(jsonl):
        if event.get("type") == "turn.failed":
            raise SystemExit(f"Codex call failed: {event.get('error')}")
        if event.get("type") == "turn.completed":
            try:
                u = event["usage"]
                cached = token_count(u.get("cached_input_tokens", 0))
                counts["input"] += token_count(u.get("input_tokens")) - cached
                counts["cached"] += cached
                counts["output"] += token_count(u.get("output_tokens"))
                found = True
            except (ValueError, KeyError, AttributeError, TypeError):
                return last_message, None
    return last_message, counts if found else None


SCOUT_SYSTEM = "You review gameplay frame sheets. Open the listed images with Read. Reply with exactly the format asked for and nothing else."


def ask(cfg, task, prompt, images=(), use=None, *, timeout=900, fallback=True):
    """One read-only reply. A Claude or Codex usage-limit failure retries once on OpenRouter (vision model
    when images are attached), like run()."""
    if images:
        use = vision_route(cfg, task, use)
    provider, _ = choice(cfg, task, use)
    try:
        return _ask(cfg, task, prompt, images, use, timeout=timeout)
    except SystemExit as exc:
        if not fallback or provider == "openrouter" or not exhausted(str(exc)):
            raise
        backup = backup_model(cfg, vision=bool(images))
        print(f"{provider} usage limit; retrying on {label(cfg, task, backup)}", flush=True)
        return _ask(cfg, task, prompt, images, backup, timeout=timeout)


# One question, one reply. Run from inside an agent session, the call would otherwise look like that agent to the
# repo's stop hook, which runs the whole test suite and can replace the JSON we asked for. Connectors only add tokens.
ALONE = ["--settings", '{"disableAllHooks": true}', "--strict-mcp-config"]


def _ask(cfg, task, prompt, images=(), use=None, *, timeout=900):
    provider, model = choice(cfg, task, use)
    images = [Path(p).resolve() for p in images]
    if images:
        prompt += "\n\nImages, in order:\n" + "\n".join(f"{i}. {p}" for i, p in enumerate(images, 1))
    extra, env = env_for(cfg, task, use)
    started = time.monotonic()
    tokens = None
    with TemporaryDirectory() as folder:
        last = Path(folder) / "last.txt"
        if provider == "codex":
            cmd = ["codex", "exec", "--color", "never", "--sandbox", "read-only", "-C", str(ROOT),
                   "--json", "-o", str(last), *extra, prompt, *[f"--image={p}" for p in images]]
        else:
            cmd = ["claude", "-p", prompt, "--output-format", "json", "--tools", "Read",
                   "--allowedTools", "Read", "--system-prompt", SCOUT_SYSTEM, *ALONE, *extra]
            # The prompt carries its own rules. CLAUDE.md and AGENTS.md would add about 11,000 tokens to every call.
            env = dict(env, CLAUDE_CODE_DISABLE_CLAUDE_MDS="1")
        try:
            proc = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True, timeout=timeout)
            if proc.returncode and (provider == "codex" or not proc.stdout):
                raise SystemExit(f"{provider} call failed: {(proc.stderr or proc.stdout)[-500:]}")
            if provider == "codex":
                reply, tokens = codex_reply(proc.stdout, last.read_text() if last.exists() else "")
            else:
                try:
                    reply, tokens = claude_reply(proc.stdout)
                except ClaudeReplyError as exc:
                    tokens = exc.counts
                    folder = cfg["work_dir"] / "agent"
                    folder.mkdir(parents=True, exist_ok=True)
                    with NamedTemporaryFile(mode="w", prefix="claude-error-", suffix=".log", dir=folder, delete=False) as f:
                        f.write(proc.stdout)
                        if proc.stderr:
                            f.write("\n" + proc.stderr)
                    raise SystemExit(f"{exc}; see {f.name}") from None
                if proc.returncode:
                    raise SystemExit(f"{provider} call failed: {(proc.stderr or reply)[-500:]}")
            if not isinstance(reply, str) or not reply.strip():
                raise SystemExit(f"{provider} returned an empty reply")
            return reply
        except FileNotFoundError:
            raise missing(cmd[0])
        finally:
            usage.record(cfg, task, provider, model, tokens, time.monotonic() - started)
