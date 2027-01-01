"""Scout reviewed gameplay and write editable memes."""
import json
import math
import re
import sqlite3
import subprocess
from pathlib import Path

import numpy as np

from storypipe import clip_review, flag_window, flags, llm, meme, projects, scan, stats, titles, trending
from storypipe.background import probe_duration
from storypipe.config import ROOT, posted


def keepers(cfg, video, use=None, only_flags=False, floor=70):
    video = Path(video)
    flag_errors = {}
    moments = []
    if not only_flags and scan.scan_path(cfg, video).exists():
        data = scan.scan(cfg, video)
        duration = data["duration"]
        moments = clip_review.review(cfg, video, data, use, flag_errors)["moments"]
    else:
        duration = probe_duration(video)
    picks = []
    for flag in flags.load(cfg, video):
        peak = int(flag["t"])
        match = min((m for m in moments if abs(peak - m["peak"]) <= 3),
                    key=lambda m: abs(peak - m["peak"]), default=None)
        if peak in flag_errors:
            continue
        try:
            start, end = flag_window.resolve(cfg, video, flag, duration, use)
        except (OSError, ValueError, SystemExit, subprocess.SubprocessError) as exc:
            flag_errors[peak] = str(exc)
            continue
        picks.append(dict(peak=peak, start=start, end=end, reason=(match or {}).get("clip_reason", ""),
                          note=flag["note"], score=(match or {}).get("clip_score")))
    for m in sorted(moments, key=lambda m: -m["clip_score"]):
        if m["clip_score"] >= floor:
            picks.append(dict(peak=int(m["peak"]), start=m["start"], end=m["end"], reason=m.get("clip_reason", ""),
                              note="", score=m["clip_score"]))
    unique = []
    for p in picks:
        p["start"], p["end"] = max(0, p["start"]), min(duration, p["end"])
        if p["end"] > p["start"] and all(abs(p["peak"] - q["peak"]) > 3 for q in unique):
            unique.append(p)
    unique.extend(dict(peak=t, error=msg) for t, msg in flag_errors.items())
    return sorted(unique, key=lambda p: p["peak"])


def draft_name(video, peak):
    stem = re.sub(r"[^a-zA-Z0-9]+", "-", video.stem).strip("-")
    return f"{stem}-{int(peak)}"


def free_path(cfg, name, video=None):
    folder = projects.memes_dir(cfg, video) if video is not None else cfg["memes_dir"]
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{name}.md"
    i = 2
    taken = posted(cfg) if "posted_file" in cfg else set()
    if "review_dir" in cfg:
        taken.update(p.stem for p in cfg["review_dir"].glob("*") if p.suffix in (".mp4", ".jpg", ".txt"))
    taken.update(p.stem for p in projects.meme_files(cfg))
    while path.stem in taken:
        path = folder / f"{name}-{i}.md"
        i += 1
    return path


def covered(cfg, video, start, end):
    for path in projects.meme_files(cfg):
        try:
            entry = meme.parse(path)
        except (OSError, ValueError, SystemExit):
            continue
        if entry["clip"].resolve() == video.resolve():
            overlap = min(end, entry["end"]) - max(start, entry["start"])
            if overlap > (end - start) / 2:
                return True
    return False


def write_meme(path, video, start, end, caption="", beats=(), options=None, *, score=None, title=None):
    clip = video.resolve()
    if clip.is_relative_to(ROOT):
        clip = clip.relative_to(ROOT)
    lines = [f"clip: {clip}", f"start: {flags.clock(start)}", f"end: {flags.clock(end)}", f"caption: {caption}"]
    if title:
        lines += [f"youtube_title: {title['title']}", f"title_pattern: {title['pattern']}"]
    if score is not None:
        lines.append(f"score: {score}")
    options = options or {}
    lines.extend(f"{k}: {options[k]}" for k in ("speed", "layout", "zoom", "audio") if k in options)
    lines.append("---")
    lines.extend(f"{at} | {text}" for at, text in beats)
    if sound := options.get("sfx"):
        lines.append(f"{sound['at']} | sfx:{sound['file']}")
    with path.open("x") as f:
        f.write("\n".join(lines) + "\n")
    return path


def parse_reply(text):
    return json.loads(re.sub(r"^\x60\x60\x60(?:json)?\s*|\s*\x60\x60\x60$", "", text.strip()))


def parse_json(text):
    result = parse_reply(text)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def sheet(cfg, video, peak, label, lo, hi, n):
    folder = (projects.sheets_dir(cfg, video) / "scout" if projects.of_video(cfg, video)
              else cfg["work_dir"] / "scout" / video.stem)
    path = folder / f"{peak}-{label}.jpg"
    scan.contact_sheet(video, lo, hi, path, n=n)
    return path


def number(value):
    return type(value) in (int, float) and math.isfinite(value)


def locate(cfg, video, keeper, use=None):
    lo, hi = keeper["start"], keeper["end"]
    image = sheet(cfg, video, keeper["peak"], "locate", lo, hi, 12)
    prompt = f"""Inspect the sheet for a visible payoff (crash, failure, stunt or escalating chaos).
Context: {json.dumps(keeper)}. Return JSON with keep (boolean), why (string), payoff
(absolute seconds), and stages (number of distinct escalating payoffs). Reject footage requiring explanation."""
    result = parse_json(llm.ask(cfg, "automemes", prompt, [image], use))
    if type(result.get("keep")) is not bool or not isinstance(result.get("why"), str):
        raise ValueError("Expected keep and why")
    if result["keep"]:
        if not number(result.get("payoff")) or not lo <= result["payoff"] <= hi:
            return dict(keep=False, why="payoff outside reviewed window")
        if type(result.get("stages")) is not int or result["stages"] < 1:
            raise ValueError("Expected a positive stage count")
    return result


def sounds():
    return sorted(p.name for p in (ROOT / "assets/soundeffects").glob("*")
                  if p.is_file() and p.suffix.lower() in (".mp3", ".wav"))


def validate_cut(cut, lo, hi, long_ok, seen, first_motion, motion_min=0, *, sound_files=None):
    errors = []
    start, end = cut.get("start"), cut.get("end")
    if not number(start) or not number(end) or not lo <= start < end <= hi:
        return ["start and end must be inside the reviewed window, in order"]
    length = end - start
    if not (8 <= length <= 20 or long_ok and 30 <= length <= 60):
        errors.append("use 8-20 seconds, or 30-60 for escalating stages")
    if not all(any(abs(t-s) <= 0.5 for s in seen) for t in (start, end)):
        errors.append("snap start and end to shown frames")
    if first_motion is not None and first_motion < motion_min:
        errors.append("first-second motion is below 25% of the recording median")
    speed = cut.get("speed")
    if not number(speed) or not 0.5 <= speed <= 2:
        errors.append("speed must be 0.5-2")
    if not number(cut.get("zoom")) or not 1 <= cut["zoom"] <= 1.5:
        errors.append("zoom must be 1-1.5")
    if cut.get("audio") not in ("game", "music", "both") or cut.get("layout") not in ("fit", "crop"):
        errors.append("invalid audio or layout")
    duration = length / speed if number(speed) and speed > 0 else 0

    def timed(cue):
        return isinstance(cue, dict) and number(cue.get("at")) and 0 <= cue["at"] <= duration
    beats = cut.get("beats")
    if not isinstance(beats, list) or len(beats) > 2:
        errors.append("use at most two beats")
    else:
        for beat in beats:
            if not timed(beat) or not isinstance(beat.get("text"), str) or not re.fullmatch(
                    r"[A-Z0-9'!?]+(?: [A-Z0-9'!?]+){0,2}", beat["text"]) or not beat["text"].isupper():
                errors.append("use timed beats of 1-3 uppercase words")
                break
    sound = cut.get("sfx")
    if sound is not None and (not number(speed) or speed <= 0 or not timed(sound) or sound.get("file") not in (sounds() if sound_files is None else sound_files)):
        errors.append("choose a listed sound effect at a valid output time")
    if not isinstance(cut.get("events"), str) or not cut["events"].strip():
        errors.append("describe the visible events")
    return errors


def motion_check(cfg, video, start):
    path = scan.signals_path(cfg, video)
    if not number(start) or start < 0 or not path.exists():
        return None, 0
    with np.load(path) as signals:
        motion = signals["motion"]
    samples = motion[math.floor(start):math.ceil(start + 1)]
    if not len(samples):
        return None, 0
    return float(samples.mean()), 0.25 * float(np.median(motion))


def select_cut(cfg, video, keeper, located, use, sound_files=None):
    if sound_files is None:
        sound_files = sounds()
    payoff = located["payoff"]
    long_ok = located["stages"] >= 2
    left, right = 0, probe_duration(video)
    if long_ok:
        lo = max(left, min(payoff - 40, right - 60))
        hi = min(right, lo + 60)
    else:
        lo, hi = max(left, payoff-14), min(right, payoff+6)
    close_lo, close_hi = max(lo, payoff-2), min(hi, payoff+2)
    times = []
    images = []
    for label, a, b, n in [("cut", lo, hi, 12), ("close", close_lo, close_hi, 8)]:
        images.append(sheet(cfg, video, keeper["peak"], label, a, b, n))
        times.extend(round(a+(b-a)*i/(n-1), 2) for i in range(n))
    prompt = f"""Edit the visible payoff at {payoff} seconds. Context: {json.dumps(keeper)}.
Start 1-3 s before the payoff builds, end ~1.5 s after it lands, something moving in the first second.
Choose 8-20 seconds, or 30-60 only for multiple escalating stages (long allowed: {long_ok}).
Start and end at shown absolute times within [{lo}, {hi}]: {times}.
Return JSON with start, end, speed (0.5-2), layout (fit/crop), zoom (1-1.5), audio (game/music/both),
sfx (null or {{at,file}} from {sound_files}), beats (0-2 {{at,text}} of 1-3 uppercase words), and events
(one line describing what happens; name Jason, Lucia or another character only when you are sure it is them). Cue times are seconds from the start of the output after applying speed."""
    for attempt in range(2):
        try:
            cut = parse_json(llm.ask(cfg, "automemes", prompt, images, use))
            errors = validate_cut(cut, lo, hi, long_ok, times, *motion_check(cfg, video, cut.get("start")),
                                  sound_files=sound_files)
            if not errors and not cut["start"] <= payoff <= cut["end"]:
                errors.append("the cut must include the payoff")
            if errors:
                raise ValueError(", ".join(errors))
            return cut, bool(attempt)
        except ValueError as exc:
            if attempt:
                raise
            prompt += f"\nCorrect these errors: {exc}"


def finish(cfg, video, keeper, use=None, *, draft=False, sound_files=None, top_examples=None):
    peak = keeper["peak"]
    if "error" in keeper:
        return [("SKIPPED", f"{peak}: {keeper['error']}")]
    try:
        located = locate(cfg, video, keeper, use)
        if not located["keep"]:
            raise ValueError(located["why"])
        start, end = keeper["start"], keeper["end"]
        cut = {}
        if not draft:
            cut, retried = select_cut(cfg, video, keeper, located, use, sound_files)
            start, end = cut["start"], cut["end"]
        if covered(cfg, video, start, end):
            raise ValueError("already covered by an existing meme")
        lines = [""] if draft else captions(cfg, keeper, cut["events"], use, retry=not retried, top_examples=top_examples)
        beats = [(b["at"], b["text"]) for b in cut.get("beats", [])]
        named = [None] if draft else youtube_titles(cfg, cut["events"], lines, use)
        results = []
        for caption, title in zip(lines, named):
            path = free_path(cfg, draft_name(video, peak), video)
            write_meme(path, video, start, end, caption, beats, cut, score=keeper.get("score"), title=title)
            try:
                duration = end-start if draft else meme.run(cfg, path)
            except (SystemExit, OSError, ValueError, subprocess.SubprocessError) as exc:
                if "review_dir" in cfg:
                    for ext in (".mp4", ".jpg", ".txt"):
                        (cfg["review_dir"] / (path.stem + ext)).unlink(missing_ok=True)
                path.unlink(missing_ok=True)
                results.append(("SKIPPED", f"{peak}: rendering {path.name} failed: {exc}"))
                continue
            try:
                from storypipe import snapshots
                provider, model = llm.choice(cfg, "automemes", use)
                snapshots.set_provenance(cfg, path.stem, "scout", provider=provider, model=model)
            except (Exception, SystemExit):
                pass  # the render already succeeded; provenance can be recorded later
            results.append(("RESULT", f"{path.stem} {duration:.1f}s"))
        return results
    except (ValueError, SystemExit, OSError, subprocess.SubprocessError) as exc:
        return [("SKIPPED", f"{peak}: {exc}")]


def run(cfg, video, use=None, only_flags=False, floor=70, *, draft=False):
    results = []
    picks = keepers(cfg, video, use, only_flags, floor)
    resources = {}
    if picks and not draft:
        resources = dict(sound_files=sounds(), top_examples=examples(cfg))
    for keeper in picks:
        try:
            results.extend(finish(cfg, video, keeper, use, draft=draft, **resources))
        except Exception as exc:
            results.append(("SKIPPED", f"{keeper['peak']}: {type(exc).__name__}: {exc}"))
    return results or [("SKIPPED", "No reviewed clips reached editing priority.")]


def drafts(cfg, video, use=None, only_flags=False, floor=70):
    return run(cfg, video, use, only_flags, floor, draft=True)


def examples(cfg, n=5):
    if not (cfg["work_dir"] / "pipeline.db").exists():
        return []
    try:
        report_rows = stats.report(cfg)["rows"]
    except (sqlite3.Error, KeyError):
        return []
    rows = [r for r in report_rows if r.get("kind") == "meme" and r.get("privacy") == "public"
            and r.get("platform") in (None, "youtube")
            and r.get("caption") and (r.get("views") is not None or r.get("kept_3s") is not None)]
    if len(rows) < 5:
        return []
    rows.sort(key=lambda r: (r.get("kept_3s") is not None, r.get("kept_3s") or 0, r.get("views") or 0), reverse=True)
    return [r["caption"] for r in rows[:n]]


def captions(cfg, keeper, events, use=None, *, retry=True, top_examples=None):
    _, heading, body = (ROOT / "AGENTS.md").read_text().partition("**Captions:**")
    if not heading:
        raise ValueError("Missing **Captions:** heading in AGENTS.md")
    rules = body.split("\n\n", 1)[0]
    context = f"Events: {events}\nCaption rules: {rules}\n{titles.caption_guide()}\nEditor's context: {json.dumps(keeper)}"
    prompt = context + "\nWrite five different captions as a JSON list of strings.\n" + (trending.manual_context() or "")
    top = examples(cfg) if top_examples is None else top_examples
    if top:
        prompt += "\nCaptions that performed well on this channel: " + json.dumps(top)
    def ask_valid(prompt, validate):
        nonlocal retry
        while True:
            try:
                return validate(parse_reply(llm.ask(cfg, "automemes", prompt, [], use)))
            except ValueError as exc:
                if not retry:
                    raise
                retry = False
                prompt += f"\nCorrect this error: {exc}"

    def candidates(rows):
        if not isinstance(rows, list) or len(rows) != 5:
            raise ValueError("expected five captions")
        for row in rows:
            if (not isinstance(row, str) or not 1 <= len(row.split()) <= 15 or len(row.splitlines()) != 1
                    or row != row.strip() or "  #" in row):
                raise ValueError("each caption needs one line of 1-15 words")
            if meme.copies_example(row):
                raise ValueError(f"{row!r} is an example from the guides, write a new caption")
        if len(set(rows)) != 5:
            raise ValueError("write five distinct captions")
        return rows

    choices = ask_valid(prompt, candidates)
    def winners(result):
        if not isinstance(result, dict):
            raise ValueError("expected a judge verdict")
        nonlocal retry
        if "best" in result and result["best"] is None:
            retry = False
            raise ValueError(f"no caption qualified: {result.get('why') or 'no reason given'}")
        best, runner = result.get("best"), result.get("runner_up")
        indices = [best] if runner is None else [best, runner]
        if any(type(i) is not int or not 0 <= i < 5 for i in indices) or best == runner:
            raise ValueError("expected distinct eligible caption indices from 0 to 4")
        return [choices[i] for i in indices]

    return ask_valid(context + "\nRank these five captions (indices 0-4): " + json.dumps(choices) +
                     '\nDisqualify real people’s names and any violation of the rules. Return JSON '
                     '{"best": index or null if none qualify, "runner_up": index or null, "why": string}. '
                     'Include a runner-up only if nearly as strong.', winners)


def youtube_titles(cfg, events, captions, use=None):
    """One YouTube title per caption. A clip whose title fails twice still renders and uploads with its caption."""
    prompt = f"""{titles.guide()}

Events: {events}
On-screen captions, one per video of this clip: {json.dumps(captions)}
Write one YouTube title with 1-3 emojis for each caption, in the same order, using only what the events say. Return a JSON list of
{len(captions)} objects {{"title": string, "pattern": one of {json.dumps(titles.PATTERNS)}}}."""
    for attempt in range(2):
        try:
            rows = parse_reply(llm.ask(cfg, "automemes", prompt, [], use))
            if not isinstance(rows, list) or len(rows) != len(captions) or not all(isinstance(r, dict) for r in rows):
                raise ValueError(f"expected {len(captions)} titles")
            for row, caption in zip(rows, captions):
                titles.check(row.get("title"), row.get("pattern"), caption)
            if len({row["title"].lower() for row in rows}) != len(rows):
                raise ValueError("write distinct titles")
            return rows
        except (ValueError, SystemExit, OSError, subprocess.SubprocessError) as exc:
            if attempt:
                print(f"  no YouTube title, the caption will be used: {exc}", flush=True)
                return [None] * len(captions)
            prompt += f"\nCorrect this error: {exc}"
