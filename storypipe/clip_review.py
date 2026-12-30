"""Select gameplay clips by reviewing footage against docs/guides/SCORING.md."""
import hashlib
import json
import re
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np

from storypipe import flags, llm, parallel, projects, scan
from storypipe.config import ROOT, read_json, write_json

GUIDE = ROOT / "docs/guides/SCORING.md"
LIMITS = {"entertainment": 20, "surprise": 40, "visual": 15, "payoff": 15, "shareability": 10}
SHEETS_AT_ONCE = 4
SHEETS_PER_CALL = 4  # eight at a time let twice as many dull moments past SAVE_AT on the 34-clip check
SAVE_AT = 45  # moments at or above this score are saved, and any confirmed section 2 event
LOOK_AGAIN = 35  # one score of the same sheet can be 10 or more points off, so anything this close is scored twice
REVIEW_PROMPT = """Inspect EVERY listed image directly. Each line gives a peak and a gameplay frame sheet.
Each sheet samples raw footage, with extra frames around the peak. An editor will cut the best 8-20 seconds out of
it, so score that cut. Do not take points off for quiet driving, menus or other dead air around the event.
Read consecutive frames as motion: a car that is upright, then sideways, has crashed or rolled.
Score only visible evidence using the attached rubric. For each peak return a JSON object with peak,
points (entertainment 0-20, surprise 0-40, visual 0-15, payoff 0-15, shareability 0-10),
must_flag (boolean, confirmed section 2 event), and reason (event, payoff or missing payoff).
Include category, angle, editing suggestion (key "editing"), and confidence as strings for all flagged clips.
Return a JSON array only. If images cannot be inspected, report an error.
{sheets}

{guide}"""


def candidates(cfg, video, data, ranges=None):
    """Include visual activity across the timeline, notebook suggestions and hand flags."""
    duration = data["duration"]
    moments = {m["peak"]: dict(m) for m in data.get("scan_candidates", data["moments"])}

    def add(t, start, end):
        peak = int(t)
        if peak in moments or not 0 <= peak < duration:
            return
        start, end = max(0, start), min(duration, end)
        if start < end:
            moments[peak] = dict(peak=peak, start=start, end=end)

    for flag in flags.load(cfg, video):
        window = (ranges or {}).get(int(flag["t"]), flags.window(flag, duration))
        add(flag["t"], *window)
    folders = dict.fromkeys([projects.rank_dir(cfg, video), cfg["work_dir"] / "rank" / video.stem])
    for path in sorted(p for folder in folders for p in folder.glob("*/*picks*.json")):
        if path.stat().st_mtime < video.stat().st_mtime:
            continue
        picks = read_json(path)
        named = Path(picks.get("video", ""))
        # Picks made before the recording moved into a project still name its old path.
        if named.resolve() == video.resolve() or named.name == video.name:
            for m in picks["moments"]:
                add(m["peak"], m["start"], m["end"])
    signal_file = scan.signals_path(cfg, video)
    if signal_file.exists():
        with np.load(signal_file) as signals:
            motion = signals["motion"]
        for start in range(0, len(motion), 120):
            peak = start + int(np.argmax(motion[start:start + 120]))
            if all(abs(peak - other) > 6 for other in moments):
                add(peak, peak - 6, peak + 6)
    folder = projects.sheets_dir(cfg, video)

    def draw(m):
        times = scan.review_times(m, data.get("dead", ()))
        # The name carries the frame times, so a moved window or a new sampling rule draws a fresh sheet.
        key = hashlib.sha256(json.dumps(times).encode()).hexdigest()[:8]
        dest = folder / f"score-{m['peak']}-{key}.jpg"
        if not dest.exists() or dest.stat().st_mtime < video.stat().st_mtime:
            scan.contact_sheet(video, m["start"], m["end"], dest, times=times)
        m["sheet"] = str(dest)

    for _ in parallel.each(draw, moments.values(), SHEETS_AT_ONCE):
        pass
    return sorted(moments.values(), key=lambda m: m["peak"])


def priority(score):
    return next(p for cutoff, p in [(90, "Exceptional"), (80, "Very High"), (70, "High"), (SAVE_AT, "Medium"),
                                    (40, "Low"), (0, "Very Low")] if score >= cutoff)


def grade(batch, rows):
    if not isinstance(rows, list):
        raise ValueError("Expected one rubric review per candidate")
    if len(batch) == len(rows) == 1 and isinstance(rows[0], dict) and ":" in str(rows[0].get("peak")):
        rows = [dict(rows[0], peak=batch[0]["peak"])]  # OpenRouter's vision model answers with the clock on the sheet
    indexed = {}
    for r in rows:
        try:
            peak = int(r["peak"])
        except (KeyError, TypeError, ValueError):
            raise ValueError("Rubric row missing an integer peak") from None
        indexed[peak] = r
    wanted = [m["peak"] for m in batch]
    if set(indexed) != set(wanted) or len(indexed) != len(wanted):
        raise ValueError(f"Expected peaks {wanted}, got {sorted(indexed)}")
    reviewed = []
    for m in batch:
        r = indexed[m["peak"]]
        points = r["points"]
        if set(points) != set(LIMITS) or any(type(points[k]) is not int or not 0 <= points[k] <= cap
                                            for k, cap in LIMITS.items()):
            raise ValueError(f"Invalid rubric points for peak {m['peak']}")
        if type(r["must_flag"]) is not bool or not isinstance(r["reason"], str) or not r["reason"].strip():
            raise ValueError(f"Missing rubric verdict for peak {m['peak']}")
        score = sum(points.values())
        details = {}
        if score >= SAVE_AT or r["must_flag"]:
            for key in ("category", "angle", "editing", "confidence"):
                if not isinstance(r.get(key), str) or not r[key].strip():
                    raise ValueError(f"Missing {key} for peak {m['peak']}")
                details[key] = r[key]
        if "score" in m:
            details["signal_score"] = m["score"]
        reviewed.append(dict(m, **details, duration=round(m["end"] - m["start"], 2),
                             score=score, clip_score=score, clip_points=points, clip_reason=r["reason"],
                             must_flag=r["must_flag"], priority=priority(score)))
    return reviewed


def average(first, second):
    """One review from two looks at the same sheet: mean points, and the wording of the look that saw more in it."""
    low, high = sorted((first, second), key=lambda m: m["clip_score"])
    points = {k: (low["clip_points"][k] + high["clip_points"][k]) // 2 for k in LIMITS}
    score = (low["clip_score"] + high["clip_score"]) // 2
    odd = [k for k in LIMITS if (low["clip_points"][k] + high["clip_points"][k]) % 2]
    for k in odd[:score - sum(points.values())]:  # halves lost to rounding, so the points still add up to the score
        points[k] += 1
    return dict(low, **dict(high, score=score, clip_score=score, clip_points=points, priority=priority(score),
                            must_flag=low["must_flag"] or high["must_flag"],
                            clip_looks=[first["clip_score"], second["clip_score"]]))


def save_review(path, data, reviewed, fingerprint, ranges=None):
    picks = []
    for m in sorted(reviewed, key=lambda m: (-m["clip_score"], m["peak"])):
        if m["clip_score"] < SAVE_AT and not m["must_flag"]:
            continue
        if any(abs(m["peak"] - p["peak"]) <= 3 for p in picks):
            continue
        # Keep the original evidence window with its score. Editors receive a full initial cut.
        explicit = (ranges or {}).get(m["peak"])
        if explicit:
            start, end = explicit
        else:
            start = m["end"] - flags.LEAD - flags.TAIL if m.get("kind") == "death" else m["peak"] - flags.LEAD
            start, end = flags.initial_window(start, data["duration"])
        picks.append(dict(m, start=start, end=end, duration=round(end - start, 3)))
    data = dict(data, scan_candidates=data.get("scan_candidates", data["moments"]),
                rubric_reviews=reviewed, rubric_version=fingerprint,
                moments=picks)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    write_json(temp, data)
    temp.replace(path)
    return data


def loads_review(text):
    """The model is asked for a JSON array. It sometimes leads with a sentence and a fence."""
    text = (text or "").strip()
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.S)
    blob = fenced.group(1).strip() if fenced else text
    try:
        return json.loads(blob)
    except json.JSONDecodeError:
        start, end = blob.find("["), blob.rfind("]")
        if 0 <= start < end:
            return json.loads(blob[start:end + 1])
        raise


def review(cfg, video, data, use=None, flag_errors=None):
    """Score frame sheets with this checkout's primary (Claude here, Codex on the other machine).
    A usage-limit exit retries the batch once on OpenRouter's vision model."""
    guide = GUIDE.read_text()
    video = Path(video)
    stat = video.stat()
    use = llm.vision_route(cfg, "automemes", use)
    route = llm.choice(cfg, "automemes", use)
    use = ":".join(filter(None, route))
    inputs = (guide, REVIEW_PROMPT, LOOK_AGAIN, llm.SCOUT_SYSTEM, route, str(video.resolve()), stat.st_mtime_ns, stat.st_size)
    fingerprint = hashlib.sha256(json.dumps(inputs).encode()).hexdigest()
    from storypipe.flag_window import resolve
    ranges = {}
    for f in flags.load(cfg, video):
        try:
            ranges[int(f["t"])] = resolve(cfg, video, f, data["duration"], use)
        except (OSError, ValueError, SystemExit, subprocess.SubprocessError) as exc:
            if flag_errors is None:
                raise
            flag_errors[int(f["t"])] = str(exc)
    items = candidates(cfg, video, data, ranges)
    prior = {}
    if data.get("rubric_version") == fingerprint:
        prior = {(m["peak"], m["start"], m["end"]): m for m in data["rubric_reviews"]}
    pending, reviewed = [], []
    for m in items:
        previous = prior.get((m["peak"], m["start"], m["end"]))
        if previous is None:
            pending.append(m)
        else:
            reviewed.append(previous)

    def ask_for(batch, route):
        sheets = "\n".join(f"{m['peak']} {m['sheet']}" for m in batch)
        prompt = REVIEW_PROMPT.format(sheets=sheets, guide=guide)
        peaks = [m["peak"] for m in batch]
        error = None
        attempts = 4 if route.startswith("openrouter") else 2  # its vision model gets the format wrong more often
        for attempt in range(attempts):
            answer = llm.ask(cfg, "automemes", prompt, [m["sheet"] for m in batch], route, fallback=False)
            try:
                return grade(batch, loads_review(answer))
            except (ValueError, KeyError, TypeError) as exc:
                error = exc
                if attempt < attempts - 1:
                    print(f"Incomplete rubric review of peaks {peaks}: {exc}; retrying", flush=True)
        raise SystemExit(f"Incomplete rubric review of peaks {peaks}: {error}")

    def score_batch(batch):
        try:
            return ask_for(batch, use)
        except SystemExit as exc:
            if use.startswith("openrouter") or not llm.exhausted(str(exc)):
                raise
        backup = llm.backup_model(cfg, vision=True)
        print(f"usage limit; scoring {len(batch)} moments on {llm.label(cfg, 'automemes', backup)}", flush=True)
        return [row for m in batch for row in ask_for([m], backup)]

    # Given several sheets at once, OpenRouter's vision model describes one clip under another clip's peak.
    per_call = 1 if use.startswith("openrouter") else SHEETS_PER_CALL

    def score_all(moments, title, merge):
        nonlocal reviewed
        batches = [moments[i:i + per_call] for i in range(0, len(moments), per_call)]
        if batches:
            print(f"{title}: {len(moments)} moments with {llm.label(cfg, 'automemes', use)}", flush=True)
        done = 0
        for _, scored in parallel.each(score_batch, batches, parallel.limit(cfg)):
            done += len(scored)
            print(f"{title}: {done} of {len(moments)} done", flush=True)
            kept = {m["peak"]: m for m in reviewed}
            kept.update({m["peak"]: merge(kept.get(m["peak"]), m) for m in scored})
            reviewed = sorted(kept.values(), key=lambda m: m["peak"])
            # Another batch can still fail. Keep finished scores so the next run skips them.
            save_review(scan.scan_path(cfg, video), data, reviewed, fingerprint, ranges)

    score_all(pending, "Reviewing footage", lambda _, new: new)
    windows = {m["peak"]: m for m in items}
    again = [windows[m["peak"]] for m in reviewed if m["clip_score"] >= LOOK_AGAIN and "clip_looks" not in m]
    # Sheets scored side by side pull on each other's score, so deal them into different batches this time.
    step = max(1, -(-len(again) // per_call))
    score_all([m for i in range(step) for m in again[i::step]], "Second look", average)
    return save_review(scan.scan_path(cfg, video), data, reviewed, fingerprint, ranges)
