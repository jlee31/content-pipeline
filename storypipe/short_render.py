"""Studio framing, timed effects and recorded speech. No generated speech or FFmpeg code in draft text."""
import math

from PIL import Image, ImageDraw, ImageFont

from storypipe import openshorts_effects as effects

FRAMES = ("center", "left", "right", "wide", "action")
STYLES = ("plain", "pop", "highlight", "off")


def settings(fields):
    frame = fields.get("frame", "center")
    style = fields.get("subtitles", "highlight")
    if frame not in FRAMES or style not in STYLES:
        raise SystemExit(f"Choose frame from {FRAMES} and subtitles from {STYLES}.")
    if frame != "center" and fields.get("layout", "fit") != "fit":
        raise SystemExit("Studio framing requires layout: fit")
    return dict(frame=frame, subtitles=style, effects=[], subwords=[])


def add_cue(item, start, end, line):
    kind, _, value = line.partition(":")
    value = value.strip()
    if not value or end is None or not 0 <= start < end <= item["duration"] + 0.001:
        raise SystemExit("Effects and subtitles need a start-end range inside the clip and a value.")
    if kind.lower() == "sub":
        item["subwords"].append(dict(start=start, end=end, text=value))
        return
    name, *args = value.split()
    try:
        strength = float(args[0]) if args else 0
    except ValueError:
        raise SystemExit("Effect strength must be a number.") from None
    if name not in effects.EFFECT_LIMITS or len(args) > 1 or not math.isfinite(strength) or strength < 0:
        raise SystemExit(f"Unknown or invalid effect: {value}")
    item["effects"].append(dict(type=name, start=start, end=end, strength=strength))


def validate(item):
    applied = effects.normalize_edits(item["effects"], item["duration"])
    if len(applied) != len(item["effects"]):
        raise SystemExit("Use at most 12 effects, ≥0.15s each, at most two flashes and no overlapping zooms.")
    item["effects"] = applied
    item["subwords"].sort(key=lambda word: word["start"])


def framed(pre, w, h, zw, zh, late, frame):
    if frame == "wide":
        # OpenShorts' general layout, keeping all of the game and its HUD in view.
        return [f"{pre},split=2[back][front]",
                f"[back]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
                "gblur=sigma=24,eq=brightness=-0.15[blur]",
                f"[front]scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2[game]",
                f"[blur][game]overlay=(W-w)/2:(H-h)/2,setsar=1{late}[base]"]
    x = {"center": 0.5, "left": 0.22, "right": 0.78}[frame]
    return [f"{pre},scale={zw}:{zh}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h}:(iw-ow)*{x}:(ih-oh)/2{late}[base]"]


def groups(words):
    """Short phrases, never across a long pause. Keep coincident words visible."""
    group = []
    for word in words:
        if group and (word["start"] - group[-1]["end"] > 0.55
                      or (word["start"] > group[-1]["start"] and
                          (len(group) >= 4 or group[-1]["text"].endswith((".", "?", "!"))))):
            yield group
            group = []
        group.append(word)
    if group:
        yield group


def _paint(width, font_path, group, active, style):
    # A fixed-height strip lets even a long clip use a single overlay input.
    img = Image.new("RGBA", (width, int(width * .32)))
    draw = ImageDraw.Draw(img)
    texts = [w["text"] for w in group]
    if style == "pop":
        texts = [texts[active].upper()]
    elif style == "highlight":
        texts = [t.upper() for t in texts]
    stroke = max(1, round(width * .005))
    size = round(width * (.092 if style == "pop" else .063))
    while True:
        font = ImageFont.truetype(font_path, size)
        widths = [draw.textlength(t, font) for t in texts]
        space = draw.textlength(" ", font)
        total = sum(widths) + space * (len(texts) - 1)
        if total < width * .92 or size <= 8:
            break
        size = max(8, int(size * width * .91 / total))
    x, y = (width - total) / 2, img.height / 2
    if style == "plain":
        inset = width * .021
        draw.rounded_rectangle((x - inset, y - size * .84, width - x + inset, y + size * .84),
                               radius=round(width * .016), fill=(0, 0, 0, 190))
    for i, (t, span) in enumerate(zip(texts, widths)):
        accent = style == "pop" or (style == "highlight" and i == active)
        draw.text((x, y), t, font=font, anchor="lm", fill="#ffde42" if accent else "white",
                  stroke_width=stroke, stroke_fill="black")
        x += span + space
    return img


def overlay(cfg, item, folder, inputs, graph, index, last):
    style = item.get("subtitles", "off")
    if style == "off" or not item.get("subwords"):
        return index, last
    width, fps = cfg["video"]["width"], cfg["video"]["fps"]
    font = cfg["memes"]["font"]
    blank = Image.new("RGBA", (width, int(width * .32)))
    blank.save(folder / "empty.png")
    frames = {0: "empty.png"}
    for group in groups(item["subwords"]):
        for i, word in enumerate(group):
            if i and style == "plain":
                continue
            t = round(word["start"] * fps)
            name = f"sub-{t}.png"
            _paint(width, font, group, i, style).save(folder / name)
            frames[t] = name
        frames[round(group[-1]["end"] * fps)] = "empty.png"
    frames[math.ceil(item["duration"] * fps)] = "empty.png"
    times = sorted(frames)
    lines = []
    for start, end in zip(times, times[1:]):
        lines += [f"file '{frames[start]}'", f"option framerate {fps}", f"duration {(end-start)/fps:.8f}"]
    lines += ["file 'empty.png'", f"option framerate {fps}"]
    timeline = folder / "subtitles.ffconcat"
    timeline.write_text("\n".join(lines) + "\n")
    inputs += ["-f", "concat", "-safe", "0", "-i", str(timeline)]
    graph.append(f"[{last}][{index}:v]overlay=x=0:y=H*0.635-h/2:eof_action=pass[subbed]")
    return index + 1, "subbed"
