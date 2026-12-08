"""Find footage that matches a description, instead of guessing from loudness.

Walks the recording in short contact sheets, asks the vision model which ranges show what the editor
described, and joins a long activity (a search, a chase, a timelapse) into one clip. Results land in
work/find/<stem>.json for Storydesk. The same description on an unchanged file reuses that result.
"""
import json
import math
import subprocess
from pathlib import Path
from tempfile import NamedTemporaryFile

from storypipe import flags, llm, scan
from storypipe.background import probe_duration
from storypipe.config import ROOT, read_json, write_json

SPAN = 120  # seconds per overview sheet
BATCH = 6


def windows(duration, span=SPAN):
    duration = float(duration)
    out = []
    t = 0.0
    while t < duration - 0.5:
        end = min(duration, t + span)
        out.append((round(t, 2), round(end, 2)))
        t = end
    return out


def loads_reply(text):
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[-1]
        text = text.removesuffix("```").strip()
    start = min((i for i in (text.find("["), text.find("{")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError("no JSON in the review")
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    return value


def rows_of(reply):
    if isinstance(reply, list):
        return reply
    if isinstance(reply, dict):
        for key in ("matches", "clips"):
            if isinstance(reply.get(key), list):
                return reply[key]
        if "start" in reply:
            return [reply]
    raise ValueError("review was not a list of clips")


def clip_match(item, bounds):
    """Keep a model range only when it sits inside one of the sheets it was shown."""
    try:
        start, end = float(item["start"]), float(item["end"])
        reason = str(item.get("reason") or "").strip()
    except (KeyError, TypeError, ValueError):
        return None
    if not reason or not math.isfinite(start) or not math.isfinite(end):
        return None
    covered = [(a, b) for a, b in bounds if start < b + 2 and end > a - 2]
    if not covered:
        return None
    lo, hi = min(a for a, _ in covered), max(b for _, b in covered)
    start, end = max(lo, start), min(hi, end)
    if end - start < 1:
        return None
    return {"start": round(start, 2), "end": round(end, 2), "reason": reason[:240]}


def merge_matches(matches, gap=20):
    """Join ranges that continue across neighboring sheets into one activity."""
    merged = []
    for m in sorted(matches, key=lambda m: (m["start"], m["end"])):
        if merged and m["start"] <= merged[-1]["end"] + gap:
            prev = merged[-1]
            prev["end"] = max(prev["end"], m["end"])
            if m["reason"] not in prev["reason"]:
                prev["reason"] = f"{prev['reason']} {m['reason']}".strip()[:240]
        else:
            merged.append(dict(m))
    return merged


def result_path(cfg, video):
    return cfg["work_dir"] / "find" / f"{Path(video).stem}.json"


def saved(cfg, video, query):
    path = result_path(cfg, video)
    if not path.exists():
        return None
    data = read_json(path)
    video = Path(video)
    if (data.get("video"), data.get("mtime"), data.get("query")) == (
            str(video.resolve()), video.stat().st_mtime_ns, query):
        return data
    return None


def _sheet(video, start, end, dest, n):
    if dest.exists() and dest.stat().st_mtime_ns >= Path(video).stat().st_mtime_ns:
        return dest
    return scan.contact_sheet(video, start, end, dest, n=n)


def reviewer(cfg, use):
    """Contact sheets have to be visible. The app-wide OpenRouter switch often names a text-only
    model; frame search then uses agents.openrouter.vision. An explicit --llm is left alone."""
    provider, model = llm.choice(cfg, "automemes", use)
    route = (cfg.get("agents") or {}).get("openrouter") or {}
    vision = route.get("vision")
    if provider == "openrouter" and vision and model == route.get("model") and model != vision:
        return f"openrouter:{vision}"
    return use


def _ask(cfg, prompt, use):
    cmd, env, _ = llm.launch(cfg, "automemes", prompt, reviewer(cfg, use), ("Read",), read_only=True)
    result = subprocess.run(cmd, cwd=ROOT, env=env, text=True, capture_output=True, timeout=300)
    if result.returncode:
        raise SystemExit(f"Clip search failed: {(result.stderr or result.stdout)[-400:]}")
    try:
        return loads_reply(result.stdout)
    except (ValueError, json.JSONDecodeError) as exc:
        raise SystemExit(f"Clip search returned no JSON: {exc}") from exc


def _overview(cfg, video, query, batch, use):
    folder = cfg["work_dir"] / "find" / Path(video).stem
    lines = []
    for start, end in batch:
        sheet = _sheet(video, start, end, folder / f"{int(start)}-{int(end)}.jpg", 8)
        lines.append(f"{start:.0f}-{end:.0f} {sheet.resolve()}")
    prompt = f"""The editor is looking for footage that matches this description:
{query}

Each line is a time range in seconds and a contact sheet of frames from that range. Yellow labels are minutes:seconds.
Inspect every image. Return a JSON array of the ranges that actually show the description. Each object is
{{"start": <seconds>, "end": <seconds>, "reason": "<what is visible>"}}.
Use absolute seconds inside the listed ranges. When the description is a long activity or a timelapse, cover the whole part of it visible on that sheet.
Return [] when none of these sheets match. Do not invent events that are not visible. JSON only.
{chr(10).join(lines)}"""
    found = []
    for item in rows_of(_ask(cfg, prompt, use)):
        match = clip_match(item, batch) if isinstance(item, dict) else None
        if match:
            found.append(match)
    return found


def _refine(cfg, video, query, match, use):
    if match["end"] - match["start"] <= 15:
        return match
    folder = cfg["work_dir"] / "find" / Path(video).stem
    n = min(32, max(8, int((match["end"] - match["start"]) / 8)))
    sheet = _sheet(video, match["start"], match["end"],
                   folder / f"tight-{int(match['start'])}-{int(match['end'])}.jpg", n)
    prompt = f"""The editor asked: {query}
This sheet covers {match['start']:.0f} to {match['end']:.0f} seconds: {sheet.resolve()}
Yellow labels are minutes:seconds. Set the tightest start and end that still include the whole matching activity.
Keep a long span when they asked for the whole activity or a timelapse.
Reply with JSON only: {{"start": <seconds>, "end": <seconds>, "reason": "<what is visible>"}}
Times must fall inside {match['start']:.0f} to {match['end']:.0f}."""
    try:
        reply = _ask(cfg, prompt, use)
        item = reply[0] if isinstance(reply, list) and reply else reply
        tightened = clip_match(item, [(match["start"], match["end"])]) if isinstance(item, dict) else None
    except (SystemExit, ValueError, TypeError):
        return match
    return tightened or match


def _store(cfg, video, query, matches, duration):
    video = Path(video)
    folder = cfg["work_dir"] / "find" / video.stem
    folder.mkdir(parents=True, exist_ok=True)
    stored = []
    for m in matches:
        dest = folder / f"match-{int(m['start'])}-{int(m['end'])}.jpg"
        _sheet(video, m["start"], m["end"], dest, 8)
        stored.append(dict(m, kind="found", query=query, peak=int(m["start"]), sheet=str(dest.resolve())))
    path = result_path(cfg, video)
    data = {"video": str(video.resolve()), "mtime": video.stat().st_mtime_ns, "duration": duration,
            "query": query, "matches": stored}
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        temp = Path(tmp.name)
    write_json(temp, data)
    temp.replace(path)
    return data


def find(cfg, video, query, use=None, *, force=False):
    query = " ".join(query.split())
    if not query:
        raise SystemExit("describe the clip you want")
    if len(query) > 400:
        raise SystemExit("keep the description under 400 characters")
    video = Path(video)
    if not video.is_file():
        raise SystemExit(f"no recording {video}")
    if not force:
        old = saved(cfg, video, query)
        if old is not None:
            _report(old["matches"], reused=True)
            return old
    duration = probe_duration(video)
    spans = windows(duration)
    found = []
    for offset in range(0, len(spans), BATCH):
        batch = spans[offset:offset + BATCH]
        print(f"Searching {flags.clock(batch[0][0])}–{flags.clock(batch[-1][1])} "
              f"({offset + 1}–{offset + len(batch)} of {len(spans)})", flush=True)
        found.extend(_overview(cfg, video, query, batch, use))
    matches = [_refine(cfg, video, query, m, use) for m in merge_matches(found)]
    data = _store(cfg, video, query, matches, duration)
    _report(data["matches"], reused=False)
    return data


def _report(matches, *, reused):
    if not matches:
        print("No matching footage.")
        return
    label = "saved match" if reused else "match"
    print(f"find: {len(matches)} {label}{'' if len(matches) == 1 else 'es'}")
    for m in matches:
        print(f"  {flags.clock(m['start'])}-{flags.clock(m['end'])}  {m['reason']}")
