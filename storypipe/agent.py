"""`auto`: for every story in stories/ without a script, run headless Claude Code (`claude -p`) in the
project so it follows CLAUDE.md's workflow for that one story: write the script, render, read the real
length, fix and re-render until it's in range. Uses the user's Claude login; no API key.
Each run's transcript goes to work/agent/<stem>.log."""
import re
import subprocess
import time

from storypipe.config import ROOT

# Headless runs can't answer permission prompts, so the agent gets exactly the tools the workflow needs.
ALLOWED = [
    "Read", "Glob", "Grep", "Write", "Edit",
    *(f"Bash(.venv/bin/python -m storypipe {c}:*)" for c in ("make", "batch", "meme", "memes", "peek")),
    "Bash(wc:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(rm review/:*)",
]
# Edit(path) rules cover every file-editing tool, Write included.
DENIED = ["Edit(stories/**)", "Edit(config.yaml)", "WebSearch", "WebFetch",
          # nothing publishes or marks posted without a human
          *(f"Bash(.venv/bin/python -m storypipe {c}:*)" for c in ("upload", "posted", "tiktok-auth")),
          "Bash(rm review/*..*)"]

PROMPT = """Do the storypipe workflow in CLAUDE.md for ONE story only: stories/{name}

1. Write scripts/{stem}.md (multi-part: {stem}-p1.md, {stem}-p2.md) following "Script file format" and
   "Writing the script" exactly. Header must include `source: stories/{name}`. Count words with wc -w first.
2. Render it: `.venv/bin/python -m storypipe make --text scripts/<file>.md`
   The video's work folder is work/<id>/ where <id> is the script's `id:` header, else the title
   slugified (lowercase, runs of non-alphanumerics -> "-", first 40 chars, trailing "-" removed), plus
   "-pN" for a part. The real length is "duration" in work/<id>/words.json.
3. Target 45-70 seconds (or the script's own `length:` range). If outside: edit the script, run
   `rm review/<id>.*`, re-render. Repeat until in range.
4. Never edit stories/ or config.yaml. Don't touch other stories' scripts or review files.
5. If CLAUDE.md says the story must be skipped, write nothing.

End your reply with exactly one line per video: `RESULT: <id> <seconds>s` or, if skipped, `SKIPPED: <reason>`."""


def pending(cfg):
    """Stories with no script yet (scripts/<stem>.md or <stem>-*.md)."""
    scripts = {p.name for p in cfg["scripts_dir"].glob("*.md")}
    out = []
    for s in sorted(cfg["stories_dir"].glob("*.md")):
        if f"{s.stem}.md" in scripts or any(n.startswith(f"{s.stem}-") for n in scripts):
            continue
        out.append(s)
    return out


def parse_results(text):
    return re.findall(r"^(RESULT|SKIPPED): (.*)$", text, re.M)


def run_one(cfg, story, timeout):
    log = cfg["work_dir"] / "agent" / f"{story.stem}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["claude", "-p", PROMPT.format(name=story.name, stem=story.stem), "--output-format", "text",
           "--permission-mode", "acceptEdits", "--allowedTools", *ALLOWED, "--disallowedTools", *DENIED]
    if model := (cfg.get("auto") or {}).get("model"):
        cmd += ["--model", model]
    with log.open("w") as f:
        proc = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, text=True, timeout=timeout)
    return proc.returncode, parse_results(log.read_text()), log


def run(cfg, limit=None):
    timeout = 60 * float((cfg.get("auto") or {}).get("timeout_min", 30))
    todo = pending(cfg)
    if limit:
        todo = todo[: int(limit)]
    print(f"auto: {len(todo)} stories without scripts")
    summary = []
    for i, story in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] {story.name}", flush=True)
        t = time.time()
        try:
            rc, results, log = run_one(cfg, story, timeout)
        except subprocess.TimeoutExpired:
            summary.append(f"  TIMEOUT      {story.name}")
            print("  timed out", flush=True)
            continue
        except FileNotFoundError:
            raise SystemExit("`claude` CLI not found; install Claude Code and log in first")
        if not results:
            summary.append(f"  FAIL         {story.name}: no RESULT line (exit {rc}), see {log.relative_to(ROOT)}")
        for kind, rest in results:
            summary.append(f"  {'ok  ' if kind == 'RESULT' else 'SKIP'}  {rest}  ({story.name})")
            print(f"  {kind}: {rest}", flush=True)
        print(f"  ({time.time() - t:.0f}s)", flush=True)
    print("\nauto done:\n" + "\n".join(summary))
    return summary
