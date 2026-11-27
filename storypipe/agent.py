"""`auto`: for every story in stories/ without a script, run headless Claude Code (`claude -p`) in the
project so it follows CLAUDE.md's workflow for that one story: write the script, render, read the real
length, fix and re-render until it's in range. Uses the user's Claude login; no API key.
Each run's transcript goes to work/agent/<stem>.log."""
import re
import subprocess
import time

from storypipe import fetch, llm, trending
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


MEMES_PROMPT = """Do CLAUDE.md's "GTA 6 clips" workflow, steps 2-5, for ONE recording only: {video}
{source}

1. Read every sheet you were pointed to (flags have none yet: peek them). Keep only moments with a clear payoff (crash, ragdoll, explosion, near miss, police chaos,
   NPC doing something dumb, stunt landing). Skip plain driving, menus and loading screens.
2. Tighten each keeper with `.venv/bin/python -m storypipe peek "{video}" <start> <end>` and read the sheet.
3. Write memes/<short-name>.md per CLAUDE.md (caption rules, 8-20 seconds, at most 2 beats). Don't overwrite
   an existing memes/ file; pick another name. Several captions on one moment are fine (own files).
4. Render them: `.venv/bin/python -m storypipe memes`
Never edit stories/, scripts/ or config.yaml.

End your reply with one line per meme: `RESULT: <name> <seconds>s`, or `SKIPPED: <reason>` if nothing is worth it."""

SCANNED = "It is already scanned: work/scan/{stem}.json lists its moments, and each has a frame sheet in work/scan/{stem}/."
FLAGGED = """The user watched it and flagged these moments by hand. They are the best picks: do them FIRST and make at least
one meme per flag unless a peek shows nothing usable there (say why in a SKIPPED line). Peek each flag before
writing it: a point flag marks the payoff (peek roughly 10s before to 5s after, then zoom in); a range is the
clip the user wants (keep its start/end unless it breaks the 8-20s rule). Use the note for the caption idea.
{flags}"""
FLAGS_ONLY = "Clip ONLY the flagged moments; ignore the scan's other moments."
TRENDING = """The user noted these TikTok sounds/hashtag/clip ideas they've seen trending; use them as
inspiration for captions or which moments to prioritize, when they fit a payoff you already picked:
{context}"""


def memes(cfg, video, use=None, only_flags=False):
    """`automemes <recording> [--flags]`: headless Claude picks the funny moments of one recording (scanned
    and/or flagged by hand in Storydesk) and writes + renders memes for them. --flags: only the flagged ones.
    Transcript: work/agent/memes-<stem>.log."""
    from pathlib import Path
    from storypipe import flags as flagmod
    trending.remind_if_stale()
    video = Path(video)
    scanned = (cfg["work_dir"] / "scan" / f"{video.stem}.json").exists()
    marked = flagmod.load(cfg, video)
    if only_flags and not marked:
        raise SystemExit(f"{video.name} has no flags: open it in Storydesk and press F at the good moments")
    if not scanned and not marked:
        raise SystemExit(f"{video.name} isn't scanned or flagged yet: run `scan` on it, or flag moments in Storydesk")
    parts = [SCANNED.format(stem=video.stem)] if scanned and not only_flags else []
    context = trending.manual_context()
    if context:
        parts.append(TRENDING.format(context=context))
    if marked:
        parts.append(FLAGGED.format(flags=flagmod.describe(marked)))
        if only_flags or not scanned:
            parts.append(FLAGS_ONLY)
    rel = video.resolve().relative_to(ROOT) if video.resolve().is_relative_to(ROOT) else video
    log = cfg["work_dir"] / "agent" / f"memes-{video.stem}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    shown = log.relative_to(ROOT) if log.is_relative_to(ROOT) else log
    cmd = ["claude", "-p", MEMES_PROMPT.format(video=rel, source="\n".join(parts)), "--output-format", "text",
           "--permission-mode", "acceptEdits", "--allowedTools", *ALLOWED,
           "--disallowedTools", *DENIED, "Edit(scripts/**)"]
    extra, env = llm.env_for(cfg, "automemes", use)
    cmd += extra
    print(f"automemes: {llm.label(cfg, 'automemes', use)} is reading the moments of {video.name} "
          f"(transcript {shown})", flush=True)
    timeout = 60 * float((cfg.get("auto") or {}).get("timeout_min", 30))
    try:
        with log.open("w") as f:
            subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, text=True, timeout=timeout,
                           env=env)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"automemes: timed out after {timeout / 60:.0f} min")
    except FileNotFoundError:
        raise SystemExit("`claude` CLI not found; install Claude Code and log in first")
    results = parse_results(log.read_text())
    for kind, rest in results:
        print(f"  {kind}: {rest}", flush=True)
    if not results:
        print(f"automemes: no RESULT lines, see {shown}")
    return results


def pending(cfg):
    """Stories with no script yet (scripts/<stem>.md or <stem>-*.md), excluding ones fetch scored below
    auto.min_score. A story with no recorded score (added via `add`/`--text` rather than `fetch`) is
    always included."""
    scripts = {p.name for p in cfg["scripts_dir"].glob("*.md")}
    min_score = (cfg.get("auto") or {}).get("min_score", 0)
    out = []
    for s in sorted(cfg["stories_dir"].glob("*.md")):
        if f"{s.stem}.md" in scripts or any(n.startswith(f"{s.stem}-") for n in scripts):
            continue
        score = fetch.score_for(cfg, s.stem)
        if score is not None and score < min_score:
            continue
        out.append(s)
    return out


def parse_results(text):
    return re.findall(r"^(RESULT|SKIPPED): (.*)$", text, re.M)


def run_one(cfg, story, timeout, use=None):
    log = cfg["work_dir"] / "agent" / f"{story.stem}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["claude", "-p", PROMPT.format(name=story.name, stem=story.stem), "--output-format", "text",
           "--permission-mode", "acceptEdits", "--allowedTools", *ALLOWED, "--disallowedTools", *DENIED]
    extra, env = llm.env_for(cfg, "auto", use)
    cmd += extra
    with log.open("w") as f:
        proc = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, text=True, timeout=timeout,
                              env=env)
    return proc.returncode, parse_results(log.read_text()), log


def run(cfg, limit=None, use=None):
    timeout = 60 * float((cfg.get("auto") or {}).get("timeout_min", 30))
    todo = pending(cfg)
    if limit:
        todo = todo[: int(limit)]
    print(f"auto: {len(todo)} stories without scripts, written by {llm.label(cfg, 'auto', use)}")
    summary = []
    for i, story in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] {story.name}", flush=True)
        t = time.time()
        try:
            rc, results, log = run_one(cfg, story, timeout, use)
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
