"""Captioned gameplay clips: content/gta/projects/<slug>/memes/<name>.md -> output/review/<name>.mp4|.jpg|.txt

    clip: content/gta/recordings/2026-11-20 21-04-11.mkv
    start: 12:31.5
    end: 12:44
    caption: when the cop says pull over but you just stole a jet
    caption_seconds: 5  # optional, from the start of the finished clip; omit for full duration
    caption_style: white  # auto (layout default) | white (text overlay) | badge (rounded white label) | tweet (tweet card at the top)
    layout: fit        # fit (default) and crop: gameplay fills the frame, caption overlaid on top |
                       #   half: gameplay fills the top half, a reaction image fills the bottom half
    zoom: 1.2          # fit/half only: >1 crops the sides so the gameplay is bigger
    image: shocked.jpg # half only: reaction image from assets/images/, fills the bottom half
    speed: 1           # 0.5-4
    ramp: 3-5 0.5x, 9-10 2x  # optional: footage seconds into the clip (as at 1x) that play slower/faster
    audio: game        # game (default) | music | both
    sound: phonk       # imported with storypipe sound
    drop: 3.5          # output seconds
    title: post text (defaults to the caption)
    youtube_title: NEVER...   # YouTube only (docs/guides/TITLES.md); without it YouTube gets the post text
    title_pattern: curiosity-warning  # which TITLES.md pattern it follows, kept to compare views
    size: 80           # optional caption font size in px (36-160); omit for memes.size in config.yaml
    ---
    1-2 | sub:hello    # footage seconds at 1x, mapped through ramps and speed. Other cues use output seconds.
    0 | M: What are you doing...
    2 | F: I'm trying
    0-2 | edit:YES SIR, I      # glowing words over the previous edit line
    3.5 | WAIT FOR IT          # punchline text over the clip at 3.5s (output time) for 2s
    8-10 | BRO WHAT            # ...or from 8s to 10s
    6.2 | sfx:vine-boom.mp3    # a ducked hit under the gameplay, faded in and out
    8-10 | reaction:son.gif    # full-screen reaction, whole picture on black
    cc: ultra          # optional: bakes a color-correction preset (natural | punchy | warm | crisp | ultra) into the render

The default caption is white text with a black stroke over the full gameplay frame. White and badge
styles are explicit alternatives. Tweet draws that same line as a post card at the top of the frame.
Storydesk's Memes timeline inserts timed sound and reaction cues in the draft.
cc comes from Storydesk's per-flag color-correction preset picker, which also lets you preview it instantly
before committing (desk/server.go's cc-preview action) -- CapCut by hand is still available as a fallback."""
import base64
import hashlib
import re
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from storypipe import config, db, projects, publish, sound as sounds, titles, trending
from storypipe import ramp, short_render
from storypipe.background import pick_music, probe_duration
from storypipe.clean import human
from storypipe.config import ROOT, done
from storypipe.render import thumbnail

DROP_FLASH = 0.08
PRE_DROP_LOWPASS = 500
PRE_DROP_MUSIC_VOL = 0.5
POST_DROP_GAME_VOL = 0.35

KEYS = {"parts", "sound", "drop", "clip", "start", "end", "caption", "caption_seconds", "caption_style", "layout", "zoom", "image", "speed", "ramp", "audio", "mic", "title", "youtube_title", "title_pattern", "cc", "size", "score", "format", "voices"}
KEYS.update({"frame", "subtitles"})
CAPTION_STYLES = {"auto", "white", "badge", "tweet"}
TWEET_BLUE = (29, 155, 240, 255)
TWEET_INK = (15, 20, 25, 255)
TWEET_GRAY = (83, 100, 113, 255)
EDIT_HOLD = 2.5
BEAT_HOLD = 2.0
PAD = 44

# Keep in sync with desk/clips.go's CCPresets -- Go uses these for the instant cc-preview cut in Storydesk,
# this applies the same filter to the final render so the preview you saw is what actually gets published.
CC_PRESETS = {
    "natural": "eq=contrast=1.08:brightness=0.02:saturation=1.05",
    "punchy": "eq=contrast=1.2:saturation=1.3:gamma=0.95",
    "warm": "eq=contrast=1.1:saturation=1.15,colorbalance=rs=0.08:gs=0.02:bs=-0.08",
    # "4K edit" look: denoise first (so compression noise isn't sharpened), a wide luma-only unsharp for
    # clarity, a tight one for edges, then contrast, slightly crushed blacks, warm highs and a vignette.
    "crisp": "hqdn3d=4:6:6:6,unsharp=7:7:0.7:3:3:0,unsharp=3:3:1.0:3:3:0,eq=contrast=1.12:saturation=1.2,curves=all='0/0 0.06/0.035 0.5/0.53 1/1',colorbalance=rm=0.03:bm=-0.03:rh=0.03:bh=-0.04,vignette=PI/6",
    # ultra is the issue-10 grade, the CapCut pass: exposure slider at 10, deeper blacks,
    # red saturation and blue highlights, then sharpen, clarity, and smart sharpen.
    # format=gbrp is required: exposure emits float frames, and cas/unsharp blow out
    # flat areas on that format.
    "ultra": "curves=preset=increase_contrast,exposure=exposure=0.10:black=0.04,selectivecolor=correction_method=absolute:reds=-0.35 0.05 0.25 0.04:whites=0.12 0 -0.2 0,format=gbrp,cas=strength=1,unsharp=7:7:0.9:7:7:0,unsharp=3:3:1.2:3:3:0",
}
# Presets that sharpen run on the gameplay *after* it's scaled to its final size, so the resize can't soften them.
AFTER_SCALE = {"crisp", "ultra"}


def score_value(path, raw):
    """Rubric score kept on the meme file for later comparison. It never goes into the caption."""
    if raw is None:
        return None
    try:
        score = int(raw)
    except ValueError:
        raise SystemExit(f"{path}: score must be a whole number from 0 to 100")
    if not 0 <= score <= 100:
        raise SystemExit(f"{path}: score must be a whole number from 0 to 100")
    return score


def seconds(text):
    """'751.5', '12:31.5' or '1:02:03' -> seconds."""
    t = 0.0
    for part in str(text).strip().split(":"):
        t = t * 60 + float(part)
    return t


def parse(path, cfg=None):
    head, sep, body = Path(path).read_text().strip().partition("\n---")
    f = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        value = value.split("  #")[0].strip()
        if key.strip().lower() in KEYS and value:  # a blank `zoom:` / `audio:` means "default", not ""
            f[key.strip().lower()] = value
    missing = {"clip", "start", "end"} - f.keys()
    if missing:
        raise SystemExit(f"{path}: missing {', '.join(sorted(missing))}")
    clip = Path(f["clip"])
    if not clip.is_absolute() and not (ROOT / clip).exists():
        clip = (Path(path).parent / clip).resolve() if (Path(path).parent / clip).is_file() else clip
    meme = {
        "id": Path(path).stem,
        "clip": clip if clip.is_absolute() else ROOT / clip,
        "start": seconds(f["start"]),
        "end": seconds(f["end"]),
        "caption": human(f.get("caption", "")),
        "caption_style": f.get("caption_style", "auto").lower(),
        "layout": f.get("layout", "fit").lower(),
        "zoom": float(f.get("zoom", 1)),
        "image": (ROOT / "assets" / "images" / f["image"]) if f.get("image") else None,
        "speed": float(f.get("speed", 1)),
        "mic": f.get("mic", "off").lower(),
        "audio": f.get("audio", "game").lower(),
        "voices": f.get("voices", "on").lower(),  # off: dialogue shows as subtitles only, no speech
        "title": human(f.get("title") or f.get("caption", "")),
        "youtube_title": human(f.get("youtube_title", "")),
        "title_pattern": f.get("title_pattern", "").lower(),
        "cc": f.get("cc", "").strip().lower(),
        "format": f.get("format", ""),
        "size": int(f["size"]) if f.get("size") else None,
        "score": score_value(path, f.get("score")),
        "beats": [],
        "dialogue": [],
        "sfx": [],
        "reactions": [],
        **short_render.settings(f),
    }
    if "caption_seconds" in f:
        try:
            duration = float(f["caption_seconds"])
        except ValueError:
            duration = 0
        if not 0 < duration < float("inf"):
            raise SystemExit(f"{path}: caption_seconds must be a positive number")
        meme["caption_seconds"] = duration
    if error := titles.problem(meme["youtube_title"], meme["title_pattern"]):
        raise SystemExit(f"{path}: {error}")
    if meme["caption_style"] not in CAPTION_STYLES:
        raise SystemExit(f"{path}: caption_style must be {', '.join(sorted(CAPTION_STYLES))}")
    if meme["size"] is not None and not 36 <= meme["size"] <= 160:
        raise SystemExit(f"{path}: size must be 36-160")
    if meme["cc"] and meme["cc"] not in CC_PRESETS:
        raise SystemExit(f"{path}: unknown cc preset {meme['cc']!r}; one of {', '.join(CC_PRESETS)}")
    if meme["layout"] == "half":
        if not meme["image"]:
            raise SystemExit(f"{path}: layout 'half' requires an image: field")
        if not meme["image"].exists():
            raise SystemExit(f"{path}: image not found: {meme['image']}")
    if meme["end"] <= meme["start"]:
        raise SystemExit(f"{path}: end must be after start")
    if not ramp.LOW <= meme["speed"] <= ramp.HIGH:
        raise SystemExit(f"{path}: speed must be 0.5-4")
    if not 1 <= meme["zoom"] <= 1.5:
        raise SystemExit(f"{path}: zoom must be 1-1.5")
    if meme["layout"] not in ("fit", "crop", "half"):
        raise SystemExit(f"{path}: layout must be fit, crop or half")
    if meme["mic"] not in ("off", "normal", "chipmunk"):
        raise SystemExit(f"{path}: mic must be off, normal or chipmunk")
    if meme["audio"] not in ("game", "music", "both"):
        raise SystemExit(f"{path}: audio must be game, music or both")
    if meme["voices"] not in ("on", "off"):
        raise SystemExit(f"{path}: voices must be on or off")
    meme["ramps"] = ramp.parse(f.get("ramp", ""), meme["end"] - meme["start"])
    duration = ramp.output(meme["ramps"], meme["end"] - meme["start"]) / meme["speed"]
    meme["duration"] = duration
    meme["sound"] = meme["drop"] = None
    if "sound" in f:
        meme["sound"] = sounds.info(cfg if cfg is not None else config.load(), f["sound"])
        try:
            meme["drop"] = seconds(f.get("drop", 0))
        except ValueError:
            raise SystemExit(f"{path}: invalid drop time")
        if not 0 <= meme["drop"] < duration:
            raise SystemExit(f"{path}: drop must be within the output clip")
    elif "drop" in f:
        raise SystemExit(f"{path}: drop requires sound")
    edits = []
    beats = []
    for line in body.splitlines():
        when, bar, text = line.partition("|")
        text = text.split("  #")[0].strip()
        if not bar or not text:
            continue
        if text[:2].upper() in ("M:", "F:"):
            speaker, words = text[0].upper(), human(text[2:].strip())
            try:
                t = seconds(when)
            except ValueError:
                t = -1
            if not 0 <= t < duration:
                raise SystemExit(f"{speaker} needs a single start time within the {duration:g}s clip.")
            if not any(c.isalnum() for c in words) or len(words) > 120:
                raise SystemExit(f"{speaker} at {t:g}s needs a spoken line of up to 120 characters.")
            meme["dialogue"].append((t, speaker, words))
            continue
        a, _, b = when.strip().partition("-")
        t = seconds(a)
        if text.lower().startswith(("fx:", "sub:")):
            end = seconds(b) if b else None
            if text.lower().startswith("sub:"):  # subtitles follow the speech in the footage
                t = ramp.output(meme["ramps"], t) / meme["speed"]
                if end is not None:
                    end = ramp.output(meme["ramps"], end) / meme["speed"]
            short_render.add_cue(meme, t, end, text)
        elif text.lower().startswith("sfx:"):
            name = text[4:].strip()
            sound = ROOT / "assets" / "soundeffects" / name
            if not sound.is_file():
                sound = ROOT / "assets" / "trending" / name
            if not sound.exists():
                raise SystemExit(f"{path}: sfx sound not found: {sound}")
            meme["sfx"].append((t, sound))
        elif text.lower().startswith("edit:"):
            words = _EMOJI.sub("", text[5:]).upper().split()
            if words:
                edits.append((t, seconds(b) if b else None, " ".join(words)))
        elif text.lower().startswith("reaction:"):
            name = text[9:].strip()
            reaction = ROOT / "assets" / "reactions" / name
            if Path(name).name != name or not reaction.is_file():
                raise SystemExit(f"{path}: reaction image not found: {name}")
            end = min(seconds(b) if b else t + 2, duration)
            if t < end:
                meme["reactions"].append((t, end, reaction))
        else:
            beats.append((t, seconds(b) if b else None, human(text)))
    short_render.validate(meme)
    meme["edits"] = []
    edits.sort(key=lambda cue: cue[0])
    for i, (start, end, text) in enumerate(edits):
        if end is None:
            following = edits[i + 1][0] if i + 1 < len(edits) else duration
            end = min(start + EDIT_HOLD, following)
        end = min(end, duration)
        if start < end:
            meme["edits"].append((start, end, text))
    # a beat lasts until its end, the next beat, or BEAT_HOLD seconds
    beats = sorted(beats, key=lambda x: x[0])  # by start only: a ranged and an unranged beat can share one
    meme["beats"] = [(a, min(b or a + BEAT_HOLD, beats[i + 1][0] if i + 1 < len(beats) else 1e9,
                             meme["duration"]), t) for i, (a, b, t) in enumerate(beats)]
    return meme


EMOJI_FONT = "/System/Library/Fonts/Apple Color Emoji.ttc"  # bitmap font: only loads at 160px, scaled per use
EMOJI_PX = 160
_EMOJI = re.compile("[\U0001F000-\U0001FAFF\u2190-\u21FF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF\uFE0F\u200D]+")
_emoji_font = None


def _runs(text):
    """(chunk, is_emoji) pieces of text, so emoji can be drawn with the color emoji font."""
    pos = 0
    for m in _EMOJI.finditer(text):
        if m.start() > pos:
            yield text[pos:m.start()], False
        if m.group().strip("\ufe0f\u200d"):
            yield m.group(), True
        pos = m.end()
    if pos < len(text):
        yield text[pos:], False


def _emoji(chunk, size):
    """The chunk drawn in color, scaled so one emoji is `size` px tall."""
    global _emoji_font
    if _emoji_font is None:
        _emoji_font = ImageFont.truetype(EMOJI_FONT, EMOJI_PX)
    w = int(ImageDraw.Draw(Image.new("RGBA", (1, 1))).textlength(chunk, font=_emoji_font))
    img = Image.new("RGBA", (max(w, 1), EMOJI_PX), (0, 0, 0, 0))
    ImageDraw.Draw(img).text((0, 0), chunk, font=_emoji_font, embedded_color=True)
    return img.resize((max(1, round(img.width * size / EMOJI_PX)), size), Image.LANCZOS)


def text_width(draw, text, font):
    return sum(_emoji(c, font.size).width if e else draw.textlength(c, font=font) for c, e in _runs(text))


def draw_line(img, x, y, text, font, anchor="ma", emoji=True, align="center", **kw):
    """draw.text for one line. x is the center, or the left edge when align is left.

    "ma": y is the top. "mm": y is the middle. Emoji use the color emoji font.
    """
    draw = ImageDraw.Draw(img)
    ascent, descent = font.getmetrics()
    base = y + ascent if anchor == "ma" else y + (ascent - descent) / 2
    cx = x if align == "left" else x - text_width(draw, text, font) / 2
    for chunk, is_emoji in _runs(text):
        if is_emoji:
            glyph = _emoji(chunk, font.size)
            if emoji:
                img.alpha_composite(glyph, (round(cx), round(base - font.size * 0.88)))
            cx += glyph.width
        else:
            draw.text((cx, base), chunk, font=font, anchor="ls", **kw)
            cx += draw.textlength(chunk, font=font)


def draw_shadow(img, x, lines, font, size):
    """Soft dark halo behind white caption lines, [(y, text)], so they read over sky, snow and headlights.

    A halo rather than a box: the gameplay still shows through around the words."""
    halo = Image.new("RGBA", img.size, (0, 0, 0, 0))
    for y, line in lines:
        draw_line(halo, x, y, line, font, emoji=False, fill=(0, 0, 0, 255),
                  stroke_width=size // 5, stroke_fill=(0, 0, 0, 255))
    alpha = halo.getchannel("A").filter(ImageFilter.GaussianBlur(size // 6)).point(lambda a: int(a * 0.6))
    img.alpha_composite(Image.merge("RGBA", (*Image.new("RGB", img.size).split(), alpha)))


def wrap(draw, text, font, max_w):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and text_width(draw, trial, font) > max_w:
            lines.append(line)
            line = word
        else:
            line = trial
    return lines + [line] if line else lines


def geometry(cfg, meme, src_w, src_h):
    """(gameplay height, gameplay top y) on the output canvas."""
    H = cfg["video"]["height"]
    if meme["layout"] == "half":
        return round(H / 2 / 2) * 2, 0
    return H, 0  # fit and crop: gameplay fills the frame; the caption is overlaid


def _tweet_counts(text):
    """Stable reply, repost, and like counts so the same caption renders the same card."""
    n = sum(ord(char) for char in text) or 1
    return 12 + n % 180, 40 + n % 900, 120 + n % 8000


def _count_label(n):
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def _tweet_actions(draw, x, y, size, replies, reposts, likes, font):
    """Comment, repost, and like marks with counts. Drawn, not a copied logo."""
    gap = size * 4.2
    for i, (kind, count) in enumerate((("reply", replies), ("repost", reposts), ("like", likes))):
        left = x + i * gap
        if kind == "reply":
            draw.rounded_rectangle((left, y, left + size, y + size * 0.72), radius=size * 0.28, outline=TWEET_GRAY, width=3)
            draw.polygon([(left + size * 0.18, y + size * 0.62), (left + size * 0.18, y + size), (left + size * 0.48, y + size * 0.62)], fill=TWEET_GRAY)
        elif kind == "repost":
            draw.arc((left, y, left + size, y + size), 20, 200, fill=TWEET_GRAY, width=3)
            draw.arc((left + size * 0.15, y + size * 0.15, left + size * 1.15, y + size * 1.15), 200, 20, fill=TWEET_GRAY, width=3)
        else:
            draw.ellipse((left, y + size * 0.16, left + size * 0.56, y + size * 0.66), fill=TWEET_GRAY)
            draw.ellipse((left + size * 0.40, y + size * 0.16, left + size * 0.96, y + size * 0.66), fill=TWEET_GRAY)
            draw.polygon(
                [(left + size * 0.06, y + size * 0.40), (left + size * 0.48, y + size), (left + size * 0.90, y + size * 0.40)],
                fill=TWEET_GRAY,
            )
        draw.text((left + size + 10, y + 2), _count_label(count), font=font, fill=TWEET_GRAY)


def _draw_tweet(img, cfg, meme):
    """A post card at the top of the frame. The caption is the post text."""
    W, H = img.size
    draw = ImageDraw.Draw(img)
    bold = cfg["memes"]["font"]
    regular = Path(bold).with_name("Arial.ttf")
    regular = str(regular if regular.is_file() else bold)
    side = int(W * 0.045)
    top = max(int(H * 0.07), 88)
    pad = int(W * 0.04)
    avatar = int(W * 0.086)
    name_px = max(32, int(W * 0.034))
    body_px = meme.get("size") or max(42, int(W * 0.046))
    text_w = W - 2 * side - 2 * pad
    while True:
        body = ImageFont.truetype(bold, body_px)
        lines = wrap(draw, meme["caption"], body, text_w)
        if len(lines) <= 4 or body_px <= 32:
            break
        body_px -= 4
    line_h = int(body_px * 1.28)
    height = pad + avatar + pad + line_h * len(lines) + pad + int(body_px * 1.15) + pad
    x0, y0, x1, y1 = side, top, W - side, top + height
    draw.rounded_rectangle((x0 + 8, y0 + 12, x1 + 8, y1 + 12), radius=40, fill=(0, 0, 0, 70))
    draw.rounded_rectangle((x0, y0, x1, y1), radius=40, fill="white")
    ax, ay = x0 + pad, y0 + pad
    draw.ellipse((ax, ay, ax + avatar, ay + avatar), fill=TWEET_BLUE)
    draw.ellipse((ax + avatar * 0.34, ay + avatar * 0.18, ax + avatar * 0.66, ay + avatar * 0.50), fill="white")
    draw.pieslice((ax + avatar * 0.18, ay + avatar * 0.52, ax + avatar * 0.82, ay + avatar * 1.05), 200, 340, fill="white")
    name = ImageFont.truetype(bold, name_px)
    handle = ImageFont.truetype(regular, max(26, name_px - 8))
    nx = ax + avatar + int(pad * 0.5)
    draw_line(img, nx, ay + 2, "me", name, align="left", fill=TWEET_INK, emoji=False)
    mark = nx + text_width(draw, "me", name) + 14
    radius = max(11, name_px // 3)
    cy = ay + name_px * 0.42
    draw.ellipse((mark, cy, mark + radius * 2, cy + radius * 2), fill=TWEET_BLUE)
    draw.line((mark + radius * 0.45, cy + radius, mark + radius * 0.9, cy + radius * 1.35), fill="white", width=3)
    draw.line((mark + radius * 0.9, cy + radius * 1.35, mark + radius * 1.6, cy + radius * 0.5), fill="white", width=3)
    draw_line(img, nx, ay + name_px + 4, "@me", handle, align="left", fill=TWEET_GRAY, emoji=False)
    y = ay + avatar + pad
    for line in lines:
        draw_line(img, x0 + pad, y, line, body, align="left", fill=TWEET_INK)
        y += line_h
    replies, reposts, likes = _tweet_counts(meme["caption"])
    _tweet_actions(draw, x0 + pad, y + pad * 0.35, max(22, body_px * 0.42), replies, reposts, likes, handle)


def copies_example(caption):
    """True when a caption is one of the example lines in CAPTIONS.md or TITLES.md, ignoring case, punctuation and emoji."""
    menu = titles.caption_guide().partition("\n## ")[2]
    examples = {" ".join(titles.words(line[2:])) for line in menu.splitlines() if line.startswith("- ") and not line.startswith("- (")}
    return " ".join(titles.words(caption)) in examples or titles.copies_example(caption)


def caption_png(cfg, meme, fg_y, dest):
    """Draw the selected caption treatment on a transparent output-sized canvas."""
    W, H, mc = cfg["video"]["width"], cfg["video"]["height"], cfg["memes"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if meme["caption"]:
        draw = ImageDraw.Draw(img)
        size = meme.get("size") or mc["size"]
        style = meme.get("caption_style", "auto")
        if style == "tweet":
            _draw_tweet(img, cfg, meme)
            img.save(dest)
            return
        # One quarter of the way down the gameplay, so the line clears the top
        # buttons on Instagram, YouTube Shorts, and TikTok. Every style shares it.
        gameplay_end = H // 2 if meme["layout"] == "half" else H
        y = max(int(H * 0.12), fg_y + int((gameplay_end - fg_y) * 0.24))
        if style in {"white", "badge"}:
            for font_size in range(size, min(size, 36) - 1, -4):
                font = ImageFont.truetype(mc["font"], font_size)
                lines = wrap(draw, meme["caption"], font, int(W * 0.8))
                spacing = max(4, font_size // 5)
                ascent, descent = font.getmetrics()
                line_h = ascent + descent + spacing
                text_w = max(text_width(draw, line, font) for line in lines)
                bounds = (W / 2 - text_w / 2, y, W / 2 + text_w / 2, y + line_h * len(lines) - spacing)
                if bounds[2] - bounds[0] <= W * 0.84 and bounds[3] <= gameplay_end - 24:
                    break
            if style == "badge":
                x0, y0, x1, y1 = bounds
                draw.rounded_rectangle((x0 - 26, y0 - 15, x1 + 26, y1 + 15), radius=20, fill="white")
            else:
                draw_shadow(img, W / 2, [(y + i * line_h, line) for i, line in enumerate(lines)], font, font_size)
            for i, line in enumerate(lines):
                draw_line(img, W / 2, y + i * line_h, line, font, fill="white" if style == "white" else "black")
        else:
            # fit, crop, and half: white text with a black stroke over the gameplay, no caption bar
            while True:
                font = ImageFont.truetype(mc["font"], size)
                lines = wrap(draw, meme["caption"], font, W - 2 * PAD)
                line_h = int(size * 1.22)
                if meme["layout"] == "half" or line_h * len(lines) <= H * 0.30 or size <= 36:
                    break
                size -= 4
            draw_shadow(img, W / 2, [(y + i * line_h, line) for i, line in enumerate(lines)], font, size)
            for line in lines:
                draw_line(img, W / 2, y, line, font, fill="white",
                          stroke_width=max(5, size // 9), stroke_fill="black")
                y += line_h
    img.save(dest)


def beat_png(cfg, text, y, dest):
    W, H, mc = cfg["video"]["width"], cfg["video"]["height"], cfg["memes"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    size = mc["beat_size"]
    font = ImageFont.truetype(mc["beat_font"], size)
    while text_width(draw, text.upper(), font) > W - 2 * PAD and size > 48:
        size -= 8
        font = ImageFont.truetype(mc["beat_font"], size)
    draw_line(img, W / 2, y, text.upper(), font, anchor="mm", fill="white",
              stroke_width=max(6, size // 12), stroke_fill="black")
    img.save(dest)


def dialogue_png(cfg, speaker, text, dest):
    width, height = cfg["video"]["width"], cfg["video"]["height"]
    img = Image.new("RGBA", (width, height))
    draw = ImageDraw.Draw(img)
    label = f"{speaker}: {text}"
    for size in range(round(width * 0.063), 5, -1):
        font = ImageFont.truetype(cfg["memes"]["font"], size)
        lines = wrap(draw, label, font, width * 0.84)
        if len(lines) <= 3 and all(text_width(draw, line, font) <= width * 0.84 for line in lines):
            break
    color = "#75dcff" if speaker == "M" else "#ff9bc9"
    for i, line in enumerate(lines):
        y = height * 0.57 + (i - (len(lines) - 1) / 2) * size * 1.22
        draw_line(img, width / 2, y, line, font, anchor="mm", fill=color,
                  stroke_width=max(2, size // 12), stroke_fill="black")
    img.save(dest)


def edit_frames(edits):
    frames = []
    for index, (a, b, text) in enumerate(edits):
        ghost = None
        if index and edits[index - 1][1] >= a - 0.5:
            ghost = edits[index - 1][2]
        count = len(text.split())
        step = min(0.3, (b - a) * 0.6 / count)
        for i in range(count):
            end = a + (i + 1) * step if i + 1 < count else b
            frames.append((a + i * step, end, i + 1, text, ghost))
    return frames


def _edit_mask(cfg, text, shown, y):
    """Measure the entire phrase so each reveal uses the same character positions."""
    width, height = cfg["video"]["width"], cfg["video"]["height"]
    style = cfg["memes"]
    limit = width - 2 * PAD
    size = style["edit_size"]
    while True:
        font = ImageFont.truetype(style["edit_font"], size)
        advance = {ch: font.getlength(ch) + size * 0.06 for ch in set(text)}
        if sum(advance[ch] for ch in text) <= limit or size <= 64:
            break
        size = max(64, size - 6)

    rows = [text]
    words = text.split()
    if sum(advance[ch] for ch in text) > limit and len(words) > 1:
        mid = len(words) // 2
        rows = [" ".join(words[:mid]), " ".join(words[mid:])]
    mask = Image.new("L", (width, height))
    for index, row in enumerate(rows):
        row_width = round(sum(advance[ch] for ch in row))
        strip = Image.new("L", (row_width, size * 2))
        draw = ImageDraw.Draw(strip)
        x = 0
        for ch in " ".join(row.split()[:shown]):
            draw.text((x, size), ch, font=font, anchor="lm", fill=255)
            x += advance[ch]
        shown -= len(row.split())
        # Even two rows can exceed the available width for long words.
        if row_width > limit:
            strip = strip.resize((limit, strip.height), Image.Resampling.LANCZOS)
        center = y + (index - (len(rows) - 1) / 2) * size
        mask.paste(strip, ((width - strip.width) // 2, round(center - size)), strip)
        if shown <= 0:
            break
    return mask, size


def edit_png(cfg, line_text, words_shown, ghost_text, dest):
    style = cfg["memes"]
    y = cfg["video"]["height"] * 0.48
    mask, size = _edit_mask(cfg, line_text, words_shown, y)
    image = Image.new("RGBA", mask.size)
    if ghost_text:
        ghost, _ = _edit_mask(cfg, ghost_text, len(ghost_text.split()), y + size * 0.55)
        image.paste(style["edit_ghost"], (0, 0, *image.size))
        image.putalpha(ghost.filter(ImageFilter.GaussianBlur(2)).point(lambda a: a * 110 / 255))
    glow = Image.new("RGBA", mask.size, style["edit_glow"])
    glow.putalpha(mask.filter(ImageFilter.GaussianBlur(size * 0.18)))
    image.alpha_composite(glow)
    image.alpha_composite(glow)
    image.paste(style["edit_color"], (0, 0, *image.size), mask)
    image.save(dest)


def media_duration(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True).stdout.strip()
    try:
        return max(0.05, float(out))
    except ValueError:
        return 0.5


def audio_track_count(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return len(out.strip().splitlines())


def src_size(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    w, h = out.strip().split(",")[:2]
    return int(w), int(h)


def atempo(speed):
    return f"{ramp.tempo_filter(speed)}," if speed != 1 else ""


def video_codec(cfg):
    """ffmpeg options for the encoder picked by memes.encoder."""
    encoder = cfg["memes"].get("encoder", "software")
    if encoder == "hardware":
        # allow_sw: Macs without a free hardware encoder (CI machines) still render.
        return ["-c:v", "h264_videotoolbox", "-allow_sw", "1", "-b:v", str(cfg["memes"]["bitrate"])]
    if encoder == "software":
        return ["-c:v", "libx264", "-preset", "medium", "-crf", str(cfg["video"]["crf"])]
    raise SystemExit(f"config.yaml: memes.encoder must be hardware or software, not {encoder!r}")


def encode(cfg, cmd, *, timeout=None):
    """Render once, retrying only if VideoToolbox itself cannot open a session."""
    at = cmd.index("-c:v")
    encoder = cmd[at + 1]
    if encoder != "h264_videotoolbox":
        subprocess.run(cmd, check=True, timeout=timeout)
        return encoder
    try:
        subprocess.run(cmd, check=True, timeout=timeout, stderr=subprocess.PIPE)
        return encoder
    except subprocess.CalledProcessError as exc:
        error = (exc.stderr or b"").decode(errors="replace")
        unavailable = ("h264_videotoolbox" in error and
                       ("Cannot create compression session" in error or "Unknown encoder" in error))
        if not unavailable and "Unrecognized option 'allow_sw'" not in error:
            print(error, flush=True)
            raise
    # Keep the exact inputs, generated overlays and audio graph from the first attempt.
    print("VideoToolbox unavailable. Retrying this render with libx264.", flush=True)
    local = {**cfg, "memes": {**cfg["memes"], "encoder": "software"}}
    fallback = cmd[:at] + video_codec(local) + cmd[at + len(video_codec(cfg)):]
    subprocess.run(fallback, check=True, timeout=timeout)
    return "libx264"


def build_cmd(cfg, meme, d, out, src=(1920, 1080), game_audio=True, music=None):
    v, mc = cfg["video"], cfg["memes"]
    W, H, dur, sp = v["width"], v["height"], meme["duration"], meme["speed"]
    fg_h, fg_y = geometry(cfg, meme, *src)
    caption_png(cfg, meme, fg_y, d / "caption.png")
    beat_y = (fg_y + fg_h + 200) if meme["layout"] == "fit" and fg_y + fg_h + 200 < H - 200 else int(H * 0.68)
    inputs = ["-ss", f"{meme['start']:.3f}", "-t", f"{meme['end'] - meme['start']:.3f}", "-i", str(meme["clip"]),
              "-loop", "1", "-i", str(d / "caption.png")]
    next_in = 2
    ramped = bool(meme.get("ramps"))
    video, game_in, mic_in = ("[rampv]", "[rampa0]", "[rampa1]") if ramped else ("[0:v]", "[0:a:0]", "[0:a:1]")
    pre = f"{video}setpts=(PTS-STARTPTS)/{sp},fps={v['fps']},setsar=1"
    late = f",{CC_PRESETS[meme['cc']]}" if meme["cc"] in AFTER_SCALE else ""
    if meme["cc"] and not late:
        pre += f",{CC_PRESETS[meme['cc']]}"
    zw = round(W * meme["zoom"] / 2) * 2
    zh = round(fg_h * meme["zoom"] / 2) * 2
    if meme["layout"] == "crop":
        graph = [f"{pre},crop=ih*{W}/{H}:ih,scale={W}:{H}:flags=lanczos{late}[base]"]
    elif meme["layout"] == "half":
        img_idx = next_in
        next_in += 1
        # the looped image is overlay's main input, so it sets the output rate (25fps unless told otherwise)
        inputs += ["-loop", "1", "-framerate", str(v["fps"]), "-i", str(meme["image"])]
        graph = [
            f"{pre},scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={W}:{fg_h}{late}[fg]",
            f"[{img_idx}:v]scale={W}:{H - fg_h}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H - fg_h},pad={W}:{H}:0:{fg_h}:color=black[imgpad]",
            "[imgpad][fg]overlay=0:0[base]",
        ]
    elif meme.get("frame") == "action":
        from storypipe.short_motion import follow
        graph = [f"{pre},{follow(meme, d, src, W, H, v['fps'])}{late}[base]"]
    elif meme.get("frame", "center") != "center":
        graph = short_render.framed(pre, W, H, zw, zh, late, meme["frame"])
    else:
        # fit: cover-crop the full frame. The caption is overlaid on top.
        graph = [f"{pre},scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={W}:{H}{late}[base]"]
    base = "base"
    if meme.get("effects"):
        fx, _ = short_render.effects.build_filter_string(meme["effects"], dur, v["fps"], W, H)
        graph.append(f"[base]{fx}[styled]")
        base = "styled"
    seconds_visible = meme.get("caption_seconds")
    enable = f":enable='lt(t,{seconds_visible})'" if seconds_visible else ""
    graph.append(f"[{base}][1:v]overlay=0:0{enable}[v0]")
    last = "v0"
    spoken = meme.get("dialogue") and meme.get("voices", "on") == "on"
    if meme.get("dialogue"):
        from storypipe import dialogue
        speech = d / "dialogue.wav"
        # Subtitles keep the voices' timing even when the voices are left out of the mix.
        subtitles = dialogue.synthesize(cfg, meme["dialogue"], dur, speech)
    if spoken:
        inputs += ["-i", str(speech)]
        # Kokoro is quieter than the -14 LUFS gameplay. Boost before keying the compressor.
        graph.append(f"[{next_in}:a]aformat=sample_rates=48000:channel_layouts=stereo,"
                     f"volume=8dB,apad,atrim=0:{dur:.3f},asplit=2[voice][voicekey]")
        next_in += 1
    if meme.get("dialogue"):
        for i, (a, b, speaker, text) in enumerate(subtitles):
            if meme.get("external_dialogue"):
                break
            image = d / f"line{i}.png"
            dialogue_png(cfg, speaker, text, image)
            inputs += ["-loop", "1", "-i", str(image)]
            graph.append(f"[{last}][{next_in}:v]overlay=0:0:enable='gte(t,{a:.3f})*lt(t,{b:.3f})'[line{i}]")
            last = f"line{i}"
            next_in += 1
    next_in, last = short_render.overlay(cfg, meme, d, inputs, graph, next_in, last)
    for i, (a, b, text) in enumerate(meme["beats"], 1):
        beat_png(cfg, text, beat_y, d / f"beat{i}.png")
        inputs += ["-loop", "1", "-i", str(d / f"beat{i}.png")]
        graph.append(f"[{last}][{next_in}:v]overlay=0:0:enable='between(t,{a:.3f},{b:.3f})'[v{i}]")
        last = f"v{i}"
        next_in += 1
    for i, (a, b, shown, text, ghost) in enumerate(edit_frames(meme.get("edits", []))):
        path = d / f"edit{i}.png"
        edit_png(cfg, text, shown, ghost, path)
        inputs += ["-loop", "1", "-i", str(path)]
        # End a completed line before the next one appears, even on an exact frame boundary.
        window = f"between(t,{a:.3f},{b:.3f})"
        if shown == len(text.split()):
            window = f"gte(t,{a:.3f})*lt(t,{b:.3f})"
        graph.append(f"[{last}][{next_in}:v]overlay=0:0:enable='{window}'[edit{i}]")
        last = f"edit{i}"
        next_in += 1
    for i, (a, b, path) in enumerate(meme.get("reactions", []), 1):
        length = b - a
        fade = min(0.15, length / 3)
        # Stills loop as image2 frames: ffmpeg 9 never ends `-stream_loop -1 -t` on a full-size JPEG.
        still = path.suffix.lower() in (".jpg", ".jpeg")
        inputs += [*(["-loop", "1"] if still else ["-stream_loop", "-1"]), "-t", f"{length:.3f}", "-i", str(path)]
        graph.append(
            # Fit the whole picture on screen, letterboxed on black, instead of cropping it to fill.
            f"[{next_in}:v]fps={v['fps']},scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos,"
            f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black,setsar=1,format=yuva420p,"
            f"fade=t=in:d={fade:.3f}:alpha=1,fade=t=out:st={max(0, length - fade):.3f}:d={fade:.3f}:alpha=1,"
            f"setpts=PTS+{a:.6f}/TB[reaction{i}]"
        )
        graph.append(
            f"[{last}][reaction{i}]overlay=0:0:enable='gte(t,{a:.3f})*lt(t,{b:.3f})'[rv{i}]"
        )
        last = f"rv{i}"
        next_in += 1
    sound = meme.get("sound")
    drop = meme["drop"] if sound else None
    duck = ""
    if sound:
        music = None
        game_audio = game_audio and meme["audio"] != "music"
        duck = f",volume={POST_DROP_GAME_VOL}"  # no drop: the song leads from the first frame
    if drop:
        inputs += ["-f", "lavfi", "-i", f"color=c=white:s={W}x{H}:r={v['fps']}"]
        graph.append(f"[{last}][{next_in}:v]overlay=0:0:enable='between(t,{drop:.3f},{drop + DROP_FLASH:.3f})'[flash]")
        last = "flash"
        next_in += 1
        duck = f",volume='if(lt(t,{drop:.3f}),1,{POST_DROP_GAME_VOL})':eval=frame"
    # loudnorm can shrink a stream (especially multi-cut AAC); pad back to the clip
    # length so amix duration=first does not cut the mic / music beds short.
    game = (f"{game_in}asetpts=PTS-STARTPTS,{atempo(sp)}loudnorm=I={mc['loudness']}:TP=-1.5:LRA=11"
            f"{duck},apad,atrim=0:{dur:.3f}[game]")
    if cfg.get("joined_editor_audio"):
        # Joined parts already passed through loudnorm. Normalizing a silent join can produce NaNs.
        game = f"{game_in}asetpts=PTS-STARTPTS,{atempo(sp)}anull{duck},apad,atrim=0:{dur:.3f}[game]"
    if music:
        inputs += ["-stream_loop", "-1", "-ss", str(music["start"]), "-i", music["file"]]
        mus = cfg["music"]
        vol = 1.0 if not game_audio else mus["volume"] * 2
        graph.append(f"[{next_in}:a]asetpts=N/SR/TB,atrim=0:{dur:.3f},volume={vol},"
                     f"afade=t=out:st={max(0, dur - 1):.3f}:d=1[music]")
        next_in += 1
    beds = []
    if sound:
        inputs += ["-i", str(sound["file"])]
        offset = drop - sound["drop"]
        delay = round(offset * 1000)
        align = f"adelay={delay}|{delay}" if offset >= 0 else f"atrim=start={-offset:.3f}"
        chain = f"[{next_in}:a]{align},asetpts=PTS-STARTPTS,apad,atrim=0:{dur:.3f}"
        if drop:
            chain += (f",lowpass=f={PRE_DROP_LOWPASS}:enable='lt(t,{drop:.3f})'"
                      f",volume='if(lt(t,{drop:.3f}),{PRE_DROP_MUSIC_VOL},1)':eval=frame")
        graph.append(chain + "[sound]")
        next_in += 1
        beds.append("[sound]")
    if game_audio:
        graph.append(game)
        beds.append("[game]")
    if music:
        beds.append("[music]")
    if not beds:
        inputs += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        graph.append(f"[{next_in}:a]anull[silence]")
        next_in += 1
        beds.append("[silence]")
    if meme.get("mic", "off") != "off":
        pitch = "aresample=48000,asetrate=72000,aresample=48000,atempo=0.666667," if meme["mic"] == "chipmunk" else ""
        graph.append(f"{mic_in}asetpts=PTS-STARTPTS,{pitch}{atempo(sp)}apad,atrim=0:{dur:.3f}[mic]")
        beds.append("[mic]")
    sfx_labels = []
    for i, (t, path) in enumerate(meme["sfx"], 1):
        inputs += ["-i", str(path)]
        delay_ms = max(0, round(t * 1000))
        held = min(media_duration(path), max(0.05, dur - t))
        fade_out = min(0.08, held / 3)
        graph.append(
            f"[{next_in}:a]aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo,"
            f"atrim=0:{held:.3f},afade=t=in:d=0.012,afade=t=out:st={max(0, held - fade_out):.3f}:d={fade_out:.3f},"
            f"volume=0.42,adelay={delay_ms}|{delay_ms},apad=whole_dur={dur:.3f}[sfx{i}]"
        )
        sfx_labels.append(f"[sfx{i}]")
        next_in += 1
    if sfx_labels:
        joined = "".join(sfx_labels)
        if len(sfx_labels) == 1:
            graph.append(f"{joined}asplit=2[sfxsc][sfxmix]")
        else:
            graph.append(
                f"{joined}amix=inputs={len(sfx_labels)}:duration=longest:normalize=0:dropout_transition=0,"
                f"asplit=2[sfxsc][sfxmix]"
            )
        if not game_audio:  # nothing to duck: drop the sidechain copy so ffmpeg accepts the graph
            graph.append("[sfxsc]anullsink")
        if game_audio:
            graph.append(
                "[game][sfxsc]sidechaincompress=threshold=0.05:ratio=2.5:attack=20:release=240:makeup=1[gamebed]"
            )
            beds = ["[gamebed]" if bed == "[game]" else bed for bed in beds]
        beds.append("[sfxmix]")
    mix = "amix=inputs={n}:duration=first:normalize=0:dropout_transition=0[a]".format(n=len(beds))
    graph.append(f"{''.join(beds)}{mix}" if len(beds) > 1 else f"{beds[0]}anull[a]")
    audio_out = "[a]"
    if spoken:
        graph.append(f"[a]apad,aresample=48000,atrim=0:{dur:.3f}[bed]")
        graph.append("[bed][voicekey]sidechaincompress=threshold=0.03:ratio=3:attack=8:release=250[ducked]")
        graph.append("[voice][ducked]amix=inputs=2:duration=first:normalize=0,alimiter=latency=1[spoken]")
        audio_out = "[spoken]"
    if ramped:
        tracks = [0] if game_audio else []
        if meme.get("mic", "off") != "off":
            tracks.append(1)
        graph[:0] = ramp.filters(meme["end"] - meme["start"], meme["ramps"], tracks)
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
        "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", audio_out,
        *video_codec(cfg), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out),
    ]


def preview_dialogue(cfg, source, draft):
    """Preview just the voices, subtitles and gameplay, using the export timeline."""
    clip = (ROOT / source).resolve()
    if not clip.is_relative_to(ROOT) or not clip.is_file():
        raise SystemExit("Select a recording inside the project.")
    head, _, body = draft.partition("\n---")
    fields = [line for line in head.splitlines()
              if line.partition(":")[0].strip().lower() in {"start", "end", "speed", "ramp", "zoom", "audio"}]
    lines = [line for line in body.splitlines() if re.match(r"^[^|]*\|\s*[mf]:", line, re.I)]
    if not lines:
        raise SystemExit("Add an M or F line first.")
    folder = cfg["work_dir"] / "meme-preview"
    folder.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=folder) as temp:
        directory = Path(temp)
        path = directory / "dialogue.md"
        path.write_text("\n".join([f"clip: {clip}", *fields, "---", *lines]))
        parsed = parse(path, cfg)
        if not 0 <= parsed["start"] < parsed["end"] or not 0 < parsed["duration"] <= 90:
            raise SystemExit("Set a preview range of up to 90 output seconds.")
        if parsed["end"] > probe_duration(clip) + 0.5:
            raise SystemExit("Preview ends past the recording.")
        small = {**cfg, "video": {**cfg["video"], "width": 360, "height": 640, "fps": 24},
                 "memes": {**cfg["memes"], "encoder": "software"}}  # -preset below is x264's
        out = directory / "preview.mp4"
        game = parsed["audio"] != "music" and audio_track_count(clip) > 0
        cmd = build_cmd(small, parsed, directory, out, src_size(clip), game_audio=game)
        cmd[cmd.index("-preset") + 1] = "ultrafast"
        subprocess.run(cmd, check=True)
        key = hashlib.sha256(path.read_bytes()).hexdigest()
        dest = folder / f"dialogue-{key}.mp4"
        out.replace(dest)
        return dest.relative_to(ROOT)


def preview_caption(cfg, draft):
    """Render a still with the same caption and gameplay layout as the exported meme."""
    cfg["work_dir"].mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=cfg["work_dir"], prefix="caption-preview-") as temp:
        directory = Path(temp)
        path = directory / "preview.md"
        path.write_text(draft.partition("\n---")[0])
        parsed = parse(path, cfg)
        for asset in (parsed["clip"], parsed["image"] if parsed["layout"] == "half" else None):
            if asset is not None and (not asset.resolve().is_relative_to(ROOT) or not asset.is_file()):
                raise SystemExit("Caption preview needs media inside the project")
        if not parsed["caption"] and not parsed["format"]:
            raise SystemExit("Add a caption before previewing it")
        parsed["mic"] = "off"
        out = directory / "preview.mp4"
        # One still frame: always use libx264. Hardware VideoToolbox options (allow_sw)
        # are unrecognized on Linux ffmpeg and this path does not go through encode().
        small = {**cfg, "memes": {**(cfg.get("memes") or {}), "encoder": "software"}}
        cmd = build_cmd(small, parsed, directory, out, src_size(parsed["clip"]), game_audio=False)
        try:
            subprocess.run([*cmd[:-1], "-frames:v", "1", str(out)], check=True, capture_output=True)
            still = subprocess.check_output(["ffmpeg", "-v", "error", "-i", str(out), "-frames:v", "1",
                                             "-vf", "scale=360:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "-"])
        except subprocess.CalledProcessError as exc:
            raise SystemExit((exc.stderr or b"Could not render the caption preview").decode(errors="replace"))
        if not still:
            raise SystemExit("No video frame at the start of the clip")
        return base64.b64encode(still).decode("ascii")


def post_text(cfg, meme, music):
    cap = (cfg.get("trending") or {}).get("max_tags", 8)
    tags = trending.merge_tags(cfg["memes"]["tags"], trending.youtube_trending(cfg, "gta"), cap)
    parts = [meme["title"], tags]
    if meme.get("youtube_title"):
        parts.append(publish.YOUTUBE_TITLE + meme["youtube_title"])
    if meme.get("sound"):
        parts.append(f"Sound: {meme['sound']['title']}")
    elif music:
        name = Path(music["file"]).name
        parts.append(cfg["music"].get("credits", {}).get(name) or f"Music: {Path(name).stem}")
    return "\n\n".join(p for p in parts if p) + "\n"


def compilation_parts(path):
    """Meme ids on a compilation draft's `parts:` line, in play order, or None for a normal meme.

        parts: fancy-car-01-toll-pass, fancy-car-03-right-of-way
        title: post text
    """
    head = Path(path).read_text().partition("\n---")[0]
    for line in head.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() == "parts":
            return [p.strip() for p in value.split("  #")[0].split(",") if p.strip()]
    return None


def check_parts(path, ids, name=None):
    """Draft files for a compilation's parts, which must be single memes in the same folder."""
    path = Path(path)
    if len(ids) < 2:
        raise SystemExit(f"{path}: parts needs at least two meme ids")
    files = []
    for part in ids:
        src = path.parent / f"{part}.md"
        if part == (name or path.stem) or not src.is_file() or compilation_parts(src) is not None:
            raise SystemExit(f"{path}: part {part!r} is not a single meme in {path.parent}")
        files.append(src)
    return files


def joined_path(path):
    """Where a compilation's joined parts live: the project's cuts/ folder, which Storydesk serves."""
    path = Path(path)
    return path.parent.parent / "cuts" / f"{path.stem}.mp4"


def join_parts(cfg, path, ids, scratch=None):
    """Render any stale part, then join the parts end to end into joined_path(path).

    The compilation draft then renders like any meme, with that file as its clip, so trims, captions,
    sound effects and reactions work the same way. A draft without clip/start/end gets them filled in.
    """
    path = Path(path)
    videos = []
    for src in check_parts(path, ids):
        if scratch is not None:
            videos.append(render_only(cfg, src, scratch / src.stem)[1])
            continue
        video = cfg["work_dir"] / "memes" / src.stem / "final.mp4"
        if not video.is_file() or video.stat().st_mtime < src.stat().st_mtime:
            run(cfg, src)
        videos.append(video)
    out = joined_path(path) if scratch is None else scratch / "joined.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    inputs = [arg for v in videos for arg in ("-i", str(v))]
    chains = "".join(f"[{i}:v]setsar=1[v{i}];" for i in range(len(videos)))
    pairs = "".join(f"[v{i}][{i}:a]" for i in range(len(videos)))
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs, "-filter_complex",
                    f"{chains}{pairs}concat=n={len(videos)}:v=1:a=1[v][a]", "-map", "[v]", "-map", "[a]",
                    "-c:v", "libx264", "-preset", "medium", "-crf", "14", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-movflags", "+faststart", str(out)], check=True)
    head, sep, body = path.read_text().partition("\n---")
    if scratch is not None:
        head = "\n".join(line for line in head.splitlines() if line.partition(":")[0].strip().lower() not in ("parts", "clip"))
    keys = {line.partition(":")[0].strip().lower() for line in head.splitlines()}
    clip = out.relative_to(ROOT) if out.is_relative_to(ROOT) else out
    missing = [f"{k}: {v}" for k, v in (("clip", clip), ("start", 0), ("end", f"{media_duration(out):.2f}"))
               if k not in keys]
    if missing:
        path.write_text(head.rstrip("\n") + "\n" + "\n".join(missing) + "\n" + (sep + body if sep else ""))
    return out


def render_only(cfg, path, out_dir):
    return render_parsed(cfg, path, out_dir, parse(path, cfg))


def render_parsed(cfg, path, out_dir, meme):
    if not meme["clip"].exists():
        raise SystemExit(f"{path}: clip not found: {meme['clip']}")
    if meme["end"] > probe_duration(meme["clip"]) + 0.5:
        raise SystemExit(f"{path}: end is past the end of {meme['clip'].name}")
    d = Path(out_dir)
    d.mkdir(parents=True, exist_ok=True)
    tracks = audio_track_count(meme["clip"])
    if meme["mic"] != "off" and tracks < 2:
        raise SystemExit("Mic effects need an isolated mic on OBS audio track 2. Set Mic to Off for this recording.")
    game_audio = meme["audio"] in ("game", "both") and tracks > 0
    music = pick_music(cfg) if not meme["sound"] and meme["audio"] in ("music", "both") else None
    out = d / "final.mp4"
    encode(cfg, build_cmd(cfg, meme, d, out, src_size(meme["clip"]), game_audio, music))
    return meme, out, music


def run(cfg, path):
    if (ids := compilation_parts(path)) is not None:
        join_parts(cfg, path, ids)
    d = cfg["work_dir"] / "memes" / Path(path).stem
    meme, out, music = render_only(cfg, path, d)
    review = cfg["review_dir"]
    review.mkdir(parents=True, exist_ok=True)
    shutil.copy(out, review / f"{meme['id']}.mp4")
    cues = meme["beats"] + meme["edits"] + meme["dialogue"]
    first_beat = min(cue[0] for cue in cues) + 0.3 if cues else meme["duration"] / 2
    thumbnail(out, review / f"{meme['id']}.jpg", at=min(first_beat, meme["duration"] - 0.1))
    (review / f"{meme['id']}.txt").write_text(post_text(cfg, meme, music))
    db.upsert_item(cfg, meme["id"], kind="meme", status="rendered")
    print(f"meme: {meme['duration']:.1f}s -> {review / (meme['id'] + '.mp4')}")
    return meme["duration"]


def is_draft(path):
    """A blank caption is a draft unless a format or timed edit supplies the content.

    automemes --drafts-only omits format, so those files stay drafts. A reaction-face
    meme can keep an empty caption.
    """
    if compilation_parts(path) is not None:  # the parts carry their own captions
        return False
    head, _, body = Path(path).read_text().partition("\n---")
    if re.search(r"^\s*[\d.: -]+\|\s*(?:edit|M|F|sub):\s*\S", body, re.MULTILINE | re.IGNORECASE):
        return False
    fields = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        key = key.strip().lower()
        if key in ("caption", "format"):
            fields[key] = value.split("  #")[0].strip()
    return not fields.get("caption") and not fields.get("format")


def batch(cfg, project=None):
    """Render every unrendered meme, or only the memes of one project slug."""
    files = projects.canonical_memes(cfg)
    if project:
        folder = projects._get(cfg, project).folder / "memes"
        files = [f for f in files if f.parent == folder]
    todo = [f for f in files if not done(cfg, f.stem)]
    drafts = [f for f in todo if is_draft(f)]  # Storydesk / automemes --drafts-only: no caption written yet
    todo = [f for f in todo if f not in drafts]
    print(f"memes: {len(todo)} new of {len(files)} in " + (f"project {project}" if project else "all meme folders")
          + (f" ({len(drafts)} caption-less drafts skipped: finish them in Storydesk Memes)" if drafts else ""))
    results = []
    for i, f in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] {f.name}")
        try:
            results.append(f"  ok   {run(cfg, f):5.1f}s  {f.name}")
        except (Exception, SystemExit) as e:
            results.append(f"  FAIL         {f.name}: {e}")
    print("\nmemes done:\n" + "\n".join(results))
