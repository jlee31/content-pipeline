"""Moments the user flagged by hand while watching a recording in Storydesk: work/flags/<stem>.json, a list of
{"t": seconds, "end": seconds or null, "note": "..."}. A flag with no end marks the payoff; one with an end is an
exact range. automemes clips these first (or only, with --flags) and `cuts` cuts them too."""
import json
from pathlib import Path

LEAD, TAIL = 8.0, 4.0  # a point flag becomes [t - LEAD, t + TAIL] for cuts / the first peek


def path(cfg, video):
    return cfg["work_dir"] / "flags" / f"{Path(video).stem}.json"


def load(cfg, video):
    p = path(cfg, video)
    try:
        raw = json.loads(p.read_text()) if p.exists() else []
    except json.JSONDecodeError:
        return []
    out = []
    for f in raw if isinstance(raw, list) else []:
        try:
            t = float(f["t"])
            end = float(f["end"]) if f.get("end") is not None else None
        except (KeyError, TypeError, ValueError):
            continue
        out.append({"t": t, "end": end if end and end > t else None, "note": str(f.get("note") or "").strip()})
    return sorted(out, key=lambda f: f["t"])


def window(f, duration=None):
    start, end = (f["t"], f["end"]) if f["end"] else (f["t"] - LEAD, f["t"] + TAIL)
    start = max(0.0, start)
    return start, min(end, duration) if duration else end


def clock(t):
    t = round(max(0.0, t), 1)  # round first, or 119.97 prints as "1:60.0"
    h, rem = divmod(t, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h)}:{int(m):02d}:{s:04.1f}" if h else f"{int(m)}:{s:04.1f}"


def describe(flags):
    """The flags as prompt lines for the agent."""
    lines = []
    for i, f in enumerate(flags, 1):
        where = f"{clock(f['t'])}-{clock(f['end'])} (exact range)" if f["end"] else f"{clock(f['t'])} (payoff around here)"
        note = f" - note: {f['note']}" if f["note"] else ""
        lines.append(f"  F{i}: {where}{note}")
    return "\n".join(lines)
