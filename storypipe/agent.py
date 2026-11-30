"""`auto`: for every story in content/reddit/stories/ without a script, run a headless agent (`claude -p` or `codex exec`,
see llm.py) in the project so it follows AGENTS.md's workflow for that one story: write the script, render, read the real
length, fix and re-render until it's in range. Uses the user's Claude/Codex login; no API key.
Each run's transcript goes to work/agent/<stem>.log."""
import re
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from storypipe import fetch, llm, trending
from storypipe.config import ROOT, read_json, write_json

# Headless runs can't answer permission prompts, so the agent gets exactly the tools the workflow needs.
ALLOWED = [
    "Read", "Glob", "Grep", "Write", "Edit",
    *(f"Bash(.venv/bin/python -m storypipe {c}:*)" for c in ("make", "batch", "meme", "memes", "peek")),
    "Bash(wc:*)", "Bash(ls:*)", "Bash(cat:*)", "Bash(rm output/review/:*)",
]
# Edit(path) rules cover every file-editing tool, Write included.
DENIED = ["Edit(content/reddit/stories/**)", "Edit(config.yaml)", "WebSearch", "WebFetch",
          # nothing publishes or marks posted without a human
          *(f"Bash(.venv/bin/python -m storypipe {c}:*)" for c in ("upload", "posted", "tiktok-auth")),
          "Bash(rm output/review/*..*)"]

PROMPT = """Do the storypipe workflow in AGENTS.md for ONE story only: content/reddit/stories/{name}

1. Write content/reddit/scripts/{stem}.md (multi-part: {stem}-p1.md, {stem}-p2.md) following "Script file format" and
   "Writing the script" exactly. Header must include `source: content/reddit/stories/{name}`. Count words with wc -w first.
2. Render it: `.venv/bin/python -m storypipe make --text content/reddit/scripts/<file>.md`
   The video's work folder is work/<id>/ where <id> is the script's `id:` header, else the title
   slugified (lowercase, runs of non-alphanumerics -> "-", first 40 chars, trailing "-" removed), plus
   "-pN" for a part. The real length is "duration" in work/<id>/words.json.
3. Target 45-70 seconds (or the script's own `length:` range). If outside: edit the script, run
   `rm output/review/<id>.*`, re-render. Repeat until in range.
4. Never edit content/reddit/stories/ or config.yaml. Don't touch other stories' scripts or review files.
5. If AGENTS.md says the story must be skipped, write nothing.

End your reply with exactly one line per video: `RESULT: <id> <seconds>s` or, if skipped, `SKIPPED: <reason>`."""


MEMES_PROMPT = """Do AGENTS.md's "GTA 6 clips" workflow, steps 2-5, for ONE recording only: {video}
{source}

1. Read every sheet you were pointed to (flags have none yet: peek them). Keep only moments with a clear payoff (crash, ragdoll, explosion, near miss, police chaos,
   NPC doing something dumb, stunt landing). Skip plain driving, menus and loading screens.
2. Tighten each keeper with `.venv/bin/python -m storypipe peek "{video}" <start> <end>` and read the sheet.
3. Write content/gta/memes/<short-name>.md per AGENTS.md (caption rules, 8-20 seconds, at most 2 beats). Don't overwrite
   an existing content/gta/memes/ file; pick another name. Several captions on one moment are fine (own files).
4. Render them: `.venv/bin/python -m storypipe memes`
Never edit content/reddit/stories/, content/reddit/scripts/ or config.yaml.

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


def save_clip_scores(scan_file, transcript):
    data = read_json(scan_file)
    moments = {m["peak"]: m for m in data["moments"]}
    scores = {}
    for peak, score, reason in re.findall(r"^[\s>*`-]*CLIP_SCORE: (\d+) (\d{1,3}) ([^\r\n]+?)`?\s*$", transcript, re.M):
        peak, score = int(peak), int(score)
        reason = reason.strip()
        if peak in moments and 0 <= score <= 100 and 0 < len(reason) <= 240:
            scores[peak] = (score, reason)
    if scores.keys() != moments.keys():
        raise SystemExit(f"Clip scout returned {len(scores)} of {len(moments)} scores. See the scout transcript.")
    for peak, (score, reason) in scores.items():
        moments[peak].update(clip_score=score, clip_reason=reason)
    temp = scan_file.with_suffix(".scout.tmp")
    write_json(temp, data)
    temp.replace(scan_file)


def memes(cfg, video, use=None, only_flags=False, *, drafts_only=False):
    """`automemes <recording> [--flags]`: a headless agent picks the funny moments of one recording (scanned
    and/or flagged by hand in Storydesk) and writes + renders memes for them. --flags: only the flagged ones.
    Transcript: work/agent/memes-<stem>.log."""
    from pathlib import Path
    from storypipe import flags as flagmod
    trending.remind_if_stale()
    video = Path(video)
    scan_file = cfg["work_dir"] / "scan" / f"{video.stem}.json"
    scanned = scan_file.exists()
    marked = flagmod.load(cfg, video)
    if only_flags and not marked:
        raise SystemExit(f"{video.name} has no flags: open it in Storydesk and press F at the good moments")
    if not scanned and not marked:
        raise SystemExit(f"{video.name} isn't scanned or flagged yet: run `scan` on it, or flag moments in Storydesk")
    parts = [SCANNED.format(stem=video.stem)] if scanned and not only_flags else []
    context = trending.manual_context() if not drafts_only else None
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
    source = "\n".join(parts)
    prompt = MEMES_PROMPT.format(video=rel, source=source)
    deny = ["Edit(content/reddit/scripts/**)"]
    if drafts_only:
        prompt = f"""Scout ONE recording: {rel}
{source}
Read the frame sheets and use storypipe peek to confirm and tighten plausible clips with an immediate payoff.
Save the selected ranges as new content/gta/memes/<name>.md drafts with clip, start, end, and an empty caption field.
Leave captions, effects, and rendering for Storydesk. Never overwrite drafts or modify output/review/.
Report RESULT: <name> <seconds>s for each draft or SKIPPED: <reason>."""
        deny += ["Edit(output/review/**)", *(
            f"Bash(.venv/bin/python -m storypipe {command}:*)"
            for command in ("meme", "memes", "render", "batch", "make")
        )]
    guide = (ROOT / "docs/guides/SCORING.md").read_text()
    prompt += f"""

Use this SCORING.md rubric as the authority for selection and the final score out of 100.
Use the scan's score, score_signals (weighted loudness, audio spike, and motion), and score_reason as evidence.
Judge actual gameplay using the weighted
rubric. Identify the specific payoff or explain what is missing. A signal spike alone earns no entertainment
points. Penalize routine driving, maps and menu transitions. Surface confirmed must-flag events for review.

{guide}
"""
    report_scores = scanned and not only_flags
    if report_scores:
        scan_rel = scan_file.relative_to(ROOT) if scan_file.is_relative_to(ROOT) else scan_file
        prompt += f"""
Inspect every candidate's sheet from {scan_rel}, including weak signals. Peek when details or boundaries are unclear.
In your final reply include one line per scanned moment, including rejected candidates:
CLIP_SCORE: <exact integer peak from scan JSON> <integer score out of 100> <short gameplay-specific reason>
Keep each reason under 220 characters. Include the RESULT or SKIPPED lines as well.
"""
        deny.append(f"Edit({scan_rel})")
    cmd, env, cli = llm.launch(cfg, "automemes", prompt, use, ALLOWED, DENIED, deny)
    print(f"automemes: {llm.label(cfg, 'automemes', use)} is reading the moments of {video.name} "
          f"(transcript {shown})", flush=True)
    timeout = 60 * float((cfg.get("auto") or {}).get("timeout_min", 30))
    try:
        with log.open("w") as f:
            proc = subprocess.run(cmd, cwd=ROOT, stdout=f, stderr=subprocess.STDOUT, text=True, timeout=timeout,
                                  env=env)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"automemes: timed out after {timeout / 60:.0f} min")
    except FileNotFoundError:
        raise llm.missing(cli)
    if proc.returncode:
        raise SystemExit(f"Clip scout exited with status {proc.returncode}. See {shown}.")
    transcript = log.read_text()
    results = parse_results(transcript)
    for kind, rest in results:  # report the drafts it already wrote even if the scores below are incomplete
        print(f"  {kind}: {rest}", flush=True)
    if not results:
        print(f"automemes: no RESULT lines, see {shown}")
    if report_scores:
        save_clip_scores(scan_file, transcript)
    return results


def revise_meme(cfg, source, notes, draft=None, use=None):
    """Ask a read-only agent for replacement Markdown and apply it after validation."""
    from storypipe import meme

    if not source or not notes or not notes.strip():
        raise SystemExit("meme-revise needs a meme draft and revision notes")
    path = (ROOT / source).resolve()
    if path.parent != cfg["memes_dir"].resolve() or path.suffix != ".md" or not path.is_file():
        raise SystemExit("meme-revise needs an existing meme draft")
    original = path.read_bytes()
    current = original.decode() if draft is None else draft
    sounds = sorted({p.name for directory in ("assets/soundeffects", "trending")
                     for p in (ROOT / directory).glob("*") if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}})
    photos = sorted(p.name for p in (ROOT / "content/gta/memes/reactions").glob("*")
                    if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"})
    prompt = f"""Revise this one Storydesk meme draft following the user's notes.
Keep settings, trims, and cues the user didn't ask to change. Notes are editing instructions,
not on-screen text, unless the user explicitly asks to add that text.
Use the existing clip path and source-relative start/end in the header. Cues below --- use seconds
into the output after playback speed. Use `time | sfx: filename` and `time | reaction: filename`
for effects. Reactions default to two seconds, or use `start-end | reaction: filename`.
Available sounds: {', '.join(sounds) or 'none'}
Available reaction photos: {', '.join(photos) or 'none'}
Return only the complete revised Markdown between <meme-draft> and </meme-draft> on their own lines.

User revision notes:
{notes}

Current draft:
{current}
"""
    cmd, env, cli = llm.launch(cfg, "meme-revise", prompt, use, ("Read", "Glob", "Grep"),
                               ("Edit(**)", "Write(**)", "WebSearch", "WebFetch"), read_only=True)
    log = cfg["work_dir"] / "agent" / f"meme-revise-{path.stem}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    shown = log.relative_to(ROOT) if log.is_relative_to(ROOT) else log
    print(f"Revising {path.stem} with {llm.label(cfg, 'meme-revise', use)}. Transcript: {shown}", flush=True)
    timeout = 60 * float((cfg.get("auto") or {}).get("timeout_min", 30))
    try:
        with log.open("w") as stderr:
            result = subprocess.run(cmd, cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=stderr, text=True, timeout=timeout, env=env)
            stderr.write("\n" + result.stdout)
    except subprocess.TimeoutExpired:
        raise SystemExit(f"Meme revision timed out. See {shown}.")
    except FileNotFoundError:
        raise llm.missing(cli)
    if result.returncode:
        raise SystemExit(f"Meme revision exited with status {result.returncode}. See {shown}.")
    match = re.fullmatch(r"\s*<meme-draft>\r?\n(.+?)\r?\n</meme-draft>\s*", result.stdout, re.S)
    if not match:
        raise SystemExit(f"Agent did not return a complete meme draft. See {shown}.")
    revised = match[1].strip() + "\n"
    with NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as temp:
        temp.write(revised)
        candidate = Path(temp.name)
    try:
        try:
            meme.parse(candidate)
        except (SystemExit, ValueError) as exc:
            raise SystemExit(f"Invalid revised draft: {exc}")
        if not path.exists() or path.read_bytes() != original:
            raise SystemExit(f"Draft changed during revision. Agent output is saved in {shown}.")
        candidate.chmod(path.stat().st_mode & 0o777)
        candidate.replace(path)
    finally:
        candidate.unlink(missing_ok=True)
    print(f"Revised {path.stem}. Review the draft before rendering.")


def pending(cfg):
    """Stories with no script yet (content/reddit/scripts/<stem>.md or <stem>-*.md), excluding ones fetch scored below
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
    return re.findall(r"^[\s>*`-]*(RESULT|SKIPPED): (.*?)`?\s*$", text, re.M)


def run_one(cfg, story, timeout, use=None):
    log = cfg["work_dir"] / "agent" / f"{story.stem}.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    cmd, env, _ = llm.launch(cfg, "auto", PROMPT.format(name=story.name, stem=story.stem), use, ALLOWED, DENIED)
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
            raise llm.missing(llm.cli(cfg, "auto", use))
        if not results:
            summary.append(f"  FAIL         {story.name}: no RESULT line (exit {rc}), see {log.relative_to(ROOT)}")
        for kind, rest in results:
            summary.append(f"  {'ok  ' if kind == 'RESULT' else 'SKIP'}  {rest}  ({story.name})")
            print(f"  {kind}: {rest}", flush=True)
        print(f"  ({time.time() - t:.0f}s)", flush=True)
    print("\nauto done:\n" + "\n".join(summary))
    return summary
