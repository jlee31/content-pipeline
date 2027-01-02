"""`auto`: for every story in content/reddit/stories/ without a script, run a headless agent (`claude -p` or `codex exec`,
see llm.py) in the project so it follows AGENTS.md's workflow for that one story: write the script, render, read the real
length, fix and re-render until it's in range. Uses the user's Claude/Codex login; no API key.
Each run's transcript goes to work/agent/<stem>.log."""
import re
import subprocess
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from storypipe import fetch, llm, parallel, projects, titles, trending, usage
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
3. Read docs/guides/CAPTIONS.md. Write {memes_dir}/<short-name>.md per AGENTS.md. Set format: to the one format the frames support. The on-screen caption does not describe what happened. Write a new line: never reuse or lightly reword an example from the guide. Drop the clip when none fits. 8-20 seconds, at most 2 beats.
   Read docs/guides/TITLES.md too. Set youtube_title: to a new title with 1-3 emojis in the one pattern the footage supports, and title_pattern: to its slug. Don't overwrite
   an existing file. Pick a name unused across legacy and project meme folders. Several formats on one moment are fine (own files).
4. Render them: `.venv/bin/python -m storypipe memes`
Never edit content/reddit/stories/, content/reddit/scripts/ or config.yaml.

End your reply with one line per meme: `RESULT: <name> <seconds>s`, or `SKIPPED: <reason>` if nothing is worth it."""

SCANNED = "It is already scanned: {scan_file} lists its moments, and each has a frame sheet in {sheets}/."
FLAGGED = """The user watched it and flagged these moments by hand. They are the best picks: do them FIRST and make at least
one meme per flag unless a peek shows nothing usable there (say why in a SKIPPED line). Peek each flag before
writing it: a point flag gives the general area (inspect at least 60s before and 45s after, then zoom in); a range is the
clip the user wants (keep its start/end). Use the note for the caption idea.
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


def edit_floor(cfg, override):
    """Rubric score at or above which a saved moment is drafted. 0 keeps every saved moment."""
    raw = (cfg.get("memes") or {}).get("min_score", 45) if override is None else override
    if isinstance(raw, bool) or isinstance(raw, float):
        raise SystemExit(f"min score must be a whole number from 0 to 100, got {raw!r}")
    try:
        score = int(raw)
    except (TypeError, ValueError):
        raise SystemExit(f"min score must be a whole number from 0 to 100, got {raw!r}")
    if not 0 <= score <= 100:
        raise SystemExit(f"min score must be a whole number from 0 to 100, got {raw!r}")
    return score


def same_recording(clip, video):
    clip, video = Path(clip), Path(video)
    if clip.exists() and video.exists():
        return clip.resolve() == video.resolve()
    return clip.name == video.name


def moment_for(start, moments):
    scored = [m for m in moments if m.get("clip_score") is not None and "start" in m and "end" in m]
    inside = [m for m in scored if m["start"] - 1 <= start <= m["end"] + 1]
    pool = inside or [m for m in scored if abs(m.get("peak", m["start"]) - start) <= 45]
    if not pool:
        return None
    return min(pool, key=lambda m: abs(m.get("peak", m["start"]) - start))


def set_score_line(text, score):
    head, sep, body = text.partition("\n---")
    lines, found = [], False
    for line in head.splitlines():
        key, _, _ = line.partition(":")
        if key.strip().lower() == "score":
            if not found:
                lines.append(f"score: {score}")
                found = True
            continue
        lines.append(line)
    if not found:
        lines.append(f"score: {score}")
    updated = "\n".join(lines) + (sep + body if sep else "")
    return updated if updated.endswith("\n") else updated + "\n"


def normalize_revised_draft(text):
    """Drop no-op `1x` ramp entries from an agent draft before validation.

    Writing `20-28 1x` to return a segment to normal speed is a common LLM mistake;
    omit those entries (or the whole ramp: line) instead of failing the revision.
    """
    from storypipe import ramp

    if not text.endswith("\n"):
        text += "\n"
    head, sep, body = text.partition("\n---")
    lines = []
    for line in head.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() != "ramp":
            lines.append(line)
            continue
        raw, comment = value, ""
        if "#" in value:
            raw, _, rest = value.partition("#")
            comment = "  #" + rest  # meme.parse only strips two-space comments
        cleaned = ramp.drop_noop_ramps(raw.strip())
        if cleaned:
            lines.append(f"ramp: {cleaned}{comment}")
        # Empty after stripping 1x → remove the ramp: line entirely.
    updated = "\n".join(lines) + (sep + body if sep else "")
    return updated if updated.endswith("\n") else updated + "\n"


def stamp_scores(memes_dir, video, moments):
    """Write each draft's rubric score from the moment it came from, so a later post can be compared with it."""
    if not memes_dir or not moments:
        return 0
    from storypipe.meme import seconds as clock_seconds
    folder = Path(memes_dir)
    if not folder.is_dir():
        return 0
    stamped = 0
    for path in folder.glob("*.md"):
        text = path.read_text()
        head = text.split("\n---", 1)[0]
        fields = {}
        for line in head.splitlines():
            key, _, value = line.partition(":")
            fields[key.strip().lower()] = value.split("  #")[0].strip()
        if "clip" not in fields or "start" not in fields or not same_recording(fields["clip"], video):
            continue
        try:
            start = clock_seconds(fields["start"])
        except ValueError:
            continue
        moment = moment_for(start, moments)
        if moment is None:
            continue
        current = text if text.endswith("\n") else text + "\n"
        updated = set_score_line(current, int(moment["clip_score"]))
        if updated != current:
            path.write_text(updated)
            stamped += 1
    return stamped


def score_list(floor, automatic):
    lines = "\n".join(
        f"- peak {m['peak']} score {int(m['clip_score'])}: {m.get('clip_reason') or 'no reason recorded'}"
        for m in automatic
    ) or "- none"
    return f"""
The editing floor for this run is {floor}. Write one meme for every peak listed below, including low scores.
Do not skip a listed peak because the payoff looks weak or the score is under 70. A low score is data:
put `score: <n>` in the file header and keep that number out of the caption and the title.
Skip overlapping repeats of the same peak. Moments below the floor stay for manual review.
Also honor explicit hand flags listed above.
{lines}
"""


_DRAFT_BLOCK = re.compile(r'<meme-draft\s+path="([^"]+)">\r?\n(.*?)\r?\n</meme-draft>', re.S)
_SOUND_EXT = {".mp3", ".wav", ".m4a", ".ogg"}
_REACTION_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp"}


def effect_library():
    """Filenames Storydesk can drop on a meme: loose files in the sound and reaction folders."""
    sounds = sorted({p.name for directory in ("assets/soundeffects", "assets/trending")
                     for p in (ROOT / directory).glob("*") if p.suffix.lower() in _SOUND_EXT})
    photos = sorted(p.name for p in (ROOT / "assets/reactions").glob("*")
                    if p.suffix.lower() in _REACTION_EXT)
    return sounds, photos


def _header_fields(text):
    fields = {}
    for line in text.split("\n---", 1)[0].splitlines():
        key, _, value = line.partition(":")
        if key.strip():
            fields[key.strip().lower()] = value.split("  #")[0].strip()
    return fields


def unfinished_drafts(cfg, video=None):
    """Caption-less meme files. With a recording, only drafts cut from that file."""
    from storypipe.meme import is_draft

    found = []
    for path in projects.meme_files(cfg):
        if not is_draft(path):
            continue
        fields = _header_fields(path.read_text())
        if video is not None and not same_recording(fields.get("clip", ""), video):
            continue
        found.append(path)
    return sorted(found, key=lambda p: (-int(_header_fields(p.read_text()).get("score") or 0), p.name))


def _moment_note(cfg, clip, start):
    scan_file = projects.scan_file(cfg, ROOT / clip)
    data = read_json(scan_file) if scan_file.is_file() else {}
    moment = moment_for(start, data.get("moments") or [])
    if moment is None:
        return "no scan note", ""
    return moment.get("clip_reason") or "no reason recorded", moment.get("editing") or ""


def finish_prompt(items, sounds, photos):
    blocks = []
    for path, text, reason, editing in items:
        blocks.append(f"### {path}\nPayoff: {reason}\nEditing note: {editing or 'tighten around the payoff'}\n{text.rstrip()}")
    return f"""Finish each meme draft below. Keep the clip path and the score line exactly as they are.
Move start and end closer to the payoff so the clip is 8-20 seconds. Stay inside the draft's current start and end.
Write a lowercase caption under 15 words. The caption is the joke the clip answers, not a description of the footage.
One or two emojis only when they sell the joke. Do not describe nudity or name a real person.
Pick the caption's shape from the caption menu and set `format:` to its slug. Then add `youtube_title:` and
`title_pattern:` from the title menu. Keep a youtube_title that is already there. You only have the payoff notes, not
the footage, so claim nothing they don't say.
Add one `time | sfx: filename` line and one `time | reaction: filename` line. Time is seconds after the new start,
on the payoff. Leave speed unset. At most one ALL CAPS beat of 1-3 words, or none.
Use only these sounds: {', '.join(sounds) or 'none'}
Use only these reactions: {', '.join(photos) or 'none'}
Do not render anything. Return one block per file and nothing else:
<meme-draft path="the path shown below">
the full markdown file
</meme-draft>

<caption-menu>
{titles.caption_guide()}
</caption-menu>
<title-menu>
{titles.guide()}
</title-menu>

{chr(10).join(blocks)}
"""


def apply_finished_draft(path, revised, original):
    """Check one agent draft and return the text to save. Raises ValueError when it should be left alone."""
    from storypipe.meme import copies_example, parse, seconds as clock_seconds

    before = _header_fields(original)
    if before.get("score", "") != "":
        revised = set_score_line(revised if revised.endswith("\n") else revised + "\n", int(before["score"]))
    revised = normalize_revised_draft(revised)
    with NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as temp:
        temp.write(revised)
        candidate = Path(temp.name)
    try:
        try:
            meme = parse(candidate)
        except (SystemExit, ValueError) as exc:
            raise ValueError(str(exc)) from exc
        after = _header_fields(revised)
        if after.get("clip") != before.get("clip"):
            raise ValueError("clip path changed")
        if before.get("score") and after.get("score") != before.get("score"):
            raise ValueError("score changed")
        if not meme["caption"].strip():
            raise ValueError("caption is empty")
        if copies_example(meme["caption"]):
            raise ValueError("caption copies an example from the guides, write a new one")
        if before.get("youtube_title"):
            if after.get("youtube_title") != before["youtube_title"]:
                raise ValueError("youtube_title changed")
        else:
            titles.check(after.get("youtube_title", ""), after.get("title_pattern", ""), meme["caption"])
        start, end = clock_seconds(before["start"]), clock_seconds(before["end"])
        if meme["start"] < start - 0.05 or meme["end"] > end + 0.05 or meme["end"] <= meme["start"]:
            raise ValueError("trim left the original window")
        if not 8 <= meme["duration"] <= 20:
            raise ValueError(f"duration {meme['duration']:.1f}s is outside 8-20s")
        if len(meme["sfx"]) != 1 or len(meme["reactions"]) != 1 or len(meme["beats"]) > 1:
            raise ValueError("needs one sound and one reaction")
        for t, _ in meme["sfx"]:
            if t < 0 or t >= meme["duration"]:
                raise ValueError("sound is outside the clip")
        for t, stop, _ in meme["reactions"]:
            if t < 0 or t >= meme["duration"] or stop <= t:
                raise ValueError("reaction is outside the clip")
        return revised
    finally:
        candidate.unlink(missing_ok=True)


def _save_finished(path, revised, original_bytes):
    if not path.exists() or path.read_bytes() != original_bytes:
        raise ValueError("draft changed during editing")
    with NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as temp:
        temp.write(revised)
        candidate = Path(temp.name)
    try:
        candidate.chmod(path.stat().st_mode & 0o777)
        candidate.replace(path)
    finally:
        candidate.unlink(missing_ok=True)


def _finish_batch(cfg, batch, sounds, photos, use, timeout):
    """Ask the agent to finish one batch. Returns (saved stems, paths still unfinished)."""
    items = []
    for path in batch:
        text = path.read_text()
        fields = _header_fields(text)
        from storypipe.meme import seconds as clock_seconds
        try:
            start = clock_seconds(fields["start"])
        except (ValueError, KeyError):
            start = 0
        reason, editing = _moment_note(cfg, fields.get("clip", path.stem), start)
        rel = path.resolve().relative_to(ROOT) if path.resolve().is_relative_to(ROOT) else path
        items.append((rel.as_posix(), text, reason, editing))
    result = llm.run(cfg, "automemes", finish_prompt(items, sounds, photos), use,
                     ("Read",), ("Edit(**)", "Write(**)", "WebSearch", "WebFetch"), read_only=True, timeout=timeout)
    if result.returncode:
        print(f"  batch failed ({result.returncode})", flush=True)
        return [], list(batch)
    saved, left = [], []
    returned = {Path(name).name: body for name, body in _DRAFT_BLOCK.findall(result.stdout or "")}
    for path in batch:
        body = returned.get(path.name)
        if body is None:
            left.append(path)
            print(f"  MISSING {path.stem}", flush=True)
            continue
        original = path.read_bytes()
        try:
            revised = apply_finished_draft(path, body.strip() + "\n", original.decode())
            _save_finished(path, revised, original)
        except ValueError as exc:
            left.append(path)
            print(f"  SKIP {path.stem}: {exc}", flush=True)
            continue
        saved.append(path.stem)
        print(f"  OK {path.stem}", flush=True)
    return saved, left


def finish_memes(cfg, video=None, use=None, batch_size=5):
    """Fill caption, trim, one sound, and one reaction on caption-less drafts, then leave rendering to `memes`."""
    from storypipe.meme import is_draft

    target = Path(video) if video else None
    todo = [p for p in unfinished_drafts(cfg, target) if is_draft(p)]
    if not todo:
        print("finish-memes: no caption-less drafts")
        return []
    sounds, photos = effect_library()
    print(f"finish-memes: {len(todo)} drafts, {len(sounds)} sounds, {len(photos)} reactions, "
          f"via {llm.label(cfg, 'automemes', use)}", flush=True)
    timeout = 60 * float((cfg.get("auto") or {}).get("timeout_min", 10))
    pending, saved = todo, []
    for attempt in (1, 2):
        if not pending:
            break
        if attempt == 2:
            print(f"finish-memes: retrying {len(pending)}", flush=True)

        def edit(i):
            batch = pending[i:i + batch_size]
            print(f"\n[{i + 1}-{i + len(batch)}/{len(pending)}] editing", flush=True)
            return _finish_batch(cfg, batch, sounds, photos, use, timeout)

        # Batches finish in any order. Sort them back so the retry and the summary follow the draft order.
        results = sorted(parallel.each(edit, range(0, len(pending), batch_size), parallel.limit(cfg)))
        still = [path for _, (_, left) in results for path in left]
        saved += [stem for _, (done, _) in results for stem in done]
        pending = still
    summary = [f"  ok   {stem}" for stem in saved]
    summary += [f"  SKIP {path.stem}" for path in pending]
    print("\nfinish-memes done:\n" + "\n".join(summary))
    return summary


def memes(cfg, video, use=None, only_flags=False, *, drafts_only=False, min_score=None, mode=None):
    """`automemes <recording> [--flags] [--min-score N]`: a headless agent writes memes for saved moments at or
    above the score floor (default 70). --flags: only the flagged ones. --mode scout uses storypipe/scout.py. Transcript: work/agent/memes-<stem>.log."""
    from pathlib import Path
    from storypipe import flags as flagmod
    trending.remind_if_stale()
    video = Path(video)
    scan_file = projects.scan_file(cfg, video)
    scanned = scan_file.exists()
    marked = flagmod.load(cfg, video)
    if only_flags and not marked:
        raise SystemExit(f"{video.name} has no flags: open it in Storydesk and press F at the good moments")
    if not scanned and not marked:
        raise SystemExit(f"{video.name} isn't scanned or flagged yet: run `scan` on it, or flag moments in Storydesk")
    mode = mode or (cfg.get("agents") or {}).get("automemes_mode", "legacy")
    floor = edit_floor(cfg, min_score)
    if mode == "scout":
        from storypipe import scout
        pick = scout.drafts if drafts_only else scout.run
        with usage.attribute_to("automemes-scout"):
            results = pick(cfg, video, use, only_flags, floor)
        for kind, rest in results:
            print(f"  {kind}: {rest}", flush=True)
        return results
    if mode != "legacy":
        raise SystemExit(f"Unknown automemes mode: {mode}")

    def relative(path):
        return path.relative_to(ROOT) if path.is_relative_to(ROOT) else path

    parts = []
    if scanned and not only_flags:
        parts.append(SCANNED.format(scan_file=relative(scan_file), sheets=relative(projects.sheets_dir(cfg, video))))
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
    folder = projects.memes_dir(cfg, video)
    memes_dir = relative(folder)
    prompt = MEMES_PROMPT.format(video=rel, source=source, memes_dir=memes_dir)
    deny = ["Edit(content/reddit/scripts/**)"]
    if drafts_only:
        prompt = f"""Scout ONE recording: {rel}
{source}
Confirm the payoff using the frame sheets and storypipe peek. Save each automatic draft at its reviewed
30-second initial range. For point flags locate the event in the surrounding footage before setting the 30-second range.
Keep explicit hand-selected ranges. Leave final trimming to the editor.
Save the selected ranges as new {memes_dir}/<name>.md drafts with clip, start, end, score, and an empty caption field.
Leave captions, effects, and rendering for Storydesk. Use names unused across all project and legacy meme folders. Never overwrite drafts or modify output/review/.
Report RESULT: <name> <seconds>s for each draft or SKIPPED: <reason>."""
        deny += ["Edit(output/review/**)", *(
            f"Bash(.venv/bin/python -m storypipe {command}:*)"
            for command in ("meme", "memes", "render", "batch", "make")
        )]
    scored_moments = []
    if scanned and not only_flags:
        from storypipe.clip_review import review
        from storypipe.scan import scan

        with usage.attribute_to("automemes-legacy"):
            reviewed = review(cfg, video, scan(cfg, video), use)
        scored_moments = reviewed["moments"]
        automatic = [m for m in scored_moments if m["clip_score"] >= floor]
        if not automatic and not marked:
            print(f"SKIPPED: No reviewed clips scored {floor} or higher.")
            return [("SKIPPED", f"No reviewed clips scored {floor} or higher.")]
        prompt += score_list(floor, automatic)
        deny.append(f"Edit({scan_file})")
    last = log.with_suffix(".last.txt")
    cmd, env, cli = llm.launch(cfg, "automemes", prompt, use, ALLOWED, DENIED, deny, json_out=True, last_file=last)
    if cli == "codex":
        last.unlink(missing_ok=True)
    started = time.monotonic()
    print(f"automemes: {llm.label(cfg, 'automemes', use)} is reading the moments of {video.name} "
          f"(transcript {shown})", flush=True)
    timeout = 60 * float((cfg.get("auto") or {}).get("timeout_min", 30))
    counts = None
    raw_log = log.with_suffix(".jsonl") if cli == "codex" else log
    try:
        with raw_log.open("w") as f:
            proc = subprocess.run(cmd, cwd=ROOT, env=env, text=True, stdout=f, stderr=subprocess.PIPE, timeout=timeout)
        raw = raw_log.read_text()
        if cli == "codex":
            last_message = last.read_text() if last.exists() else ""
            transcript, messages = llm.codex_transcript(raw, last_message)
            log.write_text(transcript + "\n")
        if proc.stderr:
            with log.open("a") as stream:
                stream.write("\n" + proc.stderr)
        if cli == "codex":
            reply, counts = llm.codex_reply(raw, messages)
        else:
            reply, counts = llm.claude_reply(raw)
        if proc.returncode:
            raise SystemExit(f"Clip scout exited with status {proc.returncode}. See {shown}.")
    except llm.ClaudeReplyError as exc:
        counts = exc.counts
        raise SystemExit(f"{exc}; see {log}") from None
    except subprocess.TimeoutExpired:
        raise SystemExit(f"automemes: timed out after {timeout / 60:.0f} min. See {raw_log}.")
    except FileNotFoundError:
        raise llm.missing(cli)
    finally:
        usage.record(cfg, "automemes-legacy", *llm.choice(cfg, "automemes", use), counts, time.monotonic() - started)
    results = list(dict.fromkeys(parse_results(reply))) if cli == "codex" else parse_results(reply)
    stamp_scores(folder, video, scored_moments)
    provider, model = llm.choice(cfg, "automemes", use)
    from storypipe import snapshots
    for kind, rest in results:
        print(f"  {kind}: {rest}", flush=True)
        if kind == "RESULT":
            name = rest.split()[0] if rest.strip() else ""
            if name:
                snapshots.set_provenance(cfg, Path(name).stem, "legacy", provider=provider, model=model)
    if not results:
        print(f"automemes: no RESULT lines, see {shown}")
    return results


def revise_meme(cfg, source, notes, draft=None, use=None):
    """Ask a read-only agent for replacement Markdown and apply it after validation."""
    from storypipe import meme

    if not source or not notes or not notes.strip():
        raise SystemExit("meme-revise needs a meme draft and revision notes")
    path = (ROOT / source).resolve()
    if not path.is_file() or path not in projects.meme_files(cfg):
        raise SystemExit("meme-revise needs an existing meme draft")
    original = path.read_bytes()
    current = original.decode() if draft is None else draft
    sounds = sorted({p.name for directory in ("assets/soundeffects", "trending")
                     for p in (ROOT / directory).glob("*") if p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg"}})
    photos = sorted(p.name for p in (ROOT / "assets/reactions").glob("*")
                    if p.suffix.lower() in {".png", ".jpg", ".jpeg", ".gif", ".webp"})
    compilation = ""
    if meme.compilation_parts(path) is not None or "parts:" in current:
        others = sorted(p.stem for p in path.parent.glob("*.md") if p != path)
        compilation = ("This draft is a compilation: `parts:` lists other memes in this folder, comma-separated, "
                       "in play order, and `clip:` is those parts joined into one video, so start/end and cue "
                       "times are seconds into the joined video. To reorder, add or remove clips, edit `parts:` "
                       "and keep `clip:`. Leave the parts' own drafts alone.\n"
                       f"Memes in this folder: {', '.join(others)}\n")
    prompt = f"""Revise this one Storydesk meme draft following the user's notes.
Keep settings, trims, and cues the user didn't ask to change. Notes are editing instructions,
not on-screen text, unless the user explicitly asks to add that text.
Use the existing clip path and source-relative start/end in the header. Cues below --- use seconds
into the output after playback speed. Use `time | sfx: filename` and `time | reaction: filename`
for effects. Reactions default to two seconds, or use `start-end | reaction: filename`.
`ramp:` lists footage ranges that play slower or faster than normal (0.5-4x, never 1x). Omit any
normal-speed (1x) segment from `ramp:` — to return a part to normal speed, remove that ramp entry
entirely instead of writing `1x`. Leave `ramp:` out when nothing is sped or slowed.
`youtube_title:` is the title on YouTube only, at most 91 characters with 1-3 emojis. If asked to write one, follow docs/guides/TITLES.md
and set `title_pattern:`.
Available sounds: {', '.join(sounds) or 'none'}
Available reaction photos: {', '.join(photos) or 'none'}
{compilation}Return only the complete revised Markdown between <meme-draft> and </meme-draft> on their own lines.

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
    # Agents often add a sentence before or after the block; the last complete block is the answer.
    blocks = re.findall(r"^<meme-draft>[ \t]*\r?\n(.+?)\r?\n</meme-draft>[ \t]*$", result.stdout, re.S | re.M)
    if not blocks:
        raise SystemExit(f"Agent did not return a complete meme draft. See {shown}.")
    revised = normalize_revised_draft(blocks[-1].strip() + "\n")
    with NamedTemporaryFile("w", dir=path.parent, suffix=".tmp", delete=False) as temp:
        temp.write(revised)
        candidate = Path(temp.name)
    try:
        try:
            ids = meme.compilation_parts(candidate)
            if ids is not None:
                meme.check_parts(candidate, ids, name=path.stem)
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
