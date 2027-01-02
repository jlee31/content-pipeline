"""Timed speed changes: footage ranges that play faster or slower than the rest of the clip.

A draft's `ramp:` header lists ranges in seconds into the clip, as the footage plays at 1x:

    ramp: 3-5 0.5x, 9-10.5 2x

The render graph retimes the selected streams before framing, mixing and global speed.
"""

LOW, HIGH = 0.5, 4
SHORTEST = 0.2


def tempo_filter(rate):
    # FFmpeg skips samples above 2x. Chain two smaller changes instead.
    if rate > 2:
        return f"atempo=2,atempo={rate / 2}"
    return f"atempo={rate}"


def _seconds(text):
    t = 0.0
    for part in text.strip().split(":"):
        t = t * 60 + float(part)
    return t


def _rate(text):
    return float(text.strip().lower().removesuffix("x"))


def drop_noop_ramps(text):
    """Strip no-op normal-speed ranges (`1x` / `1.0x`) from a ramp header value.

    Agents often write `20-28 1x` to "reset" a segment to normal speed. Those entries
    are meaningless (everything between real ramps is already 1x) and must be omitted,
    not rejected. Genuinely invalid speeds stay so parse() can refuse them.
    """
    kept = []
    for item in filter(None, (part.strip() for part in (text or "").split(","))):
        span, _, rate = item.rpartition(" ")
        a, dash, b = span.strip().partition("-")
        try:
            # Only drop a well-formed start-end range at 1x. Malformed items stay
            # so parse() can reject them instead of silently dropping a real speed.
            if dash and abs(_rate(rate) - 1) < 1e-9:
                _seconds(a)
                _seconds(b)
                continue
        except ValueError:
            pass
        kept.append(item)
    return ", ".join(kept)


def parse(text, length):
    """`3-5 0.5x, 9-10 2` -> [(3.0, 5.0, 0.5), (9.0, 10.0, 2.0)], sorted and checked against the clip."""
    ramps = []
    for item in filter(None, (part.strip() for part in (text or "").split(","))):
        span, _, rate = item.rpartition(" ")
        a, dash, b = span.strip().partition("-")
        try:
            a, b, rate = _seconds(a), _seconds(b), _rate(rate)
        except ValueError:
            raise SystemExit(f"ramp: write each range as start-end speed, like 3-5 0.5x (got {item!r})") from None
        if not dash:
            raise SystemExit(f"ramp: {item!r} needs a start-end range")
        if not LOW <= rate <= HIGH or rate == 1:
            raise SystemExit(f"ramp: speed must be {LOW}-{HIGH}x and not 1x (got {item!r})")
        if not 0 <= a < b <= length + 0.001 or b - a < SHORTEST:
            raise SystemExit(f"ramp: {item!r} must be at least {SHORTEST}s and inside the {length:g}s clip")
        ramps.append((a, min(b, length), rate))
    ramps.sort()
    for (_, end, _), (start, _, _) in zip(ramps, ramps[1:]):
        if start < end:
            raise SystemExit("ramp: ranges overlap")
    return ramps


def segments(ramps, length):
    """Every stretch of the clip with its speed, 1x between ramps."""
    parts, at = [], 0.0
    for a, b, rate in ramps:
        if a > at:
            parts.append((at, a, 1.0))
        parts.append((a, b, rate))
        at = b
    if at < length:
        parts.append((at, length, 1.0))
    return [p for p in parts if p[1] - p[0] > 1e-6]


def output(ramps, t):
    """Ramped time of footage second t."""
    return sum((min(t, b) - a) / rate for a, b, rate in segments(ramps, max(t, 0)) if a < t)


def footage(ramps, out, length):
    """Footage second shown at ramped time `out` (inverse of output)."""
    elapsed = 0.0
    for a, b, rate in segments(ramps, length):
        span = (b - a) / rate
        if out <= elapsed + span:
            return a + (out - elapsed) * rate
        elapsed += span
    return length


def filters(length, ramps, tracks):
    """Feed the final render directly. Prefix labels to avoid overlay and mixer names."""
    parts = segments(ramps, length)
    n = len(parts)
    graph = [f"[0:v]setpts=PTS-STARTPTS,split={n}" + "".join(f"[rv{i}]" for i in range(n))]
    for j in tracks:
        graph.append(f"[0:a:{j}]asetpts=PTS-STARTPTS,asplit={n}" + "".join(f"[ra{j}s{i}]" for i in range(n)))
    joined = ""
    for i, (a, b, rate) in enumerate(parts):
        graph.append(f"[rv{i}]trim=start={a:.3f}:end={b:.3f},settb=AVTB,setpts=(PTS-STARTPTS)/{rate}[rV{i}]")
        joined += f"[rV{i}]"
        for j in tracks:
            tempo = f",{tempo_filter(rate)}" if rate != 1 else ""
            graph.append(f"[ra{j}s{i}]atrim=start={a:.3f}:end={b:.3f},asetpts=PTS-STARTPTS{tempo}[rA{j}s{i}]")
            joined += f"[rA{j}s{i}]"
    outs = "[rampv]" + "".join(f"[rampa{j}]" for j in tracks)
    graph.append(f"{joined}concat=n={n}:v=1:a={len(tracks)}{outs}")
    return graph
