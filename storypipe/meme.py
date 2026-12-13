"""Captioned gameplay clips: memes/<name>.md -> review/<name>.mp4|.jpg|.txt

    clip: videos/gta6/2026-11-20 21-04-11.mkv
    start: 12:31.5
    end: 12:44
    caption: when the cop says pull over but you just stole a jet
    layout: fit        # fit (default) and crop: gameplay fills the frame, caption overlaid on top |
                       #   half: gameplay fills the top half, a reaction image fills the bottom half
    zoom: 1.2          # fit/half only: >1 crops the sides so the gameplay is bigger
    image: shocked.jpg # half only: reaction image from images/, fills the bottom half
    speed: 1           # 0.5-2
    audio: game        # game (default) | music | both
    title: post text (defaults to the caption)
    size: 80           # optional caption font size in px (36-160); omit for memes.size in config.yaml
    ---
    3.5 | WAIT FOR IT          # punchline text over the clip at 3.5s (output time) for 2s
    8-10 | BRO WHAT            # ...or from 8s to 10s
    6.2 | sfx:vine-boom.mp3    # mixes trending/vine-boom.mp3 in at 6.2s instead of drawing text
    cc: ultra          # optional: bakes a color-correction preset (natural | punchy | warm | ultra) into the render

The top caption is white text with a black stroke over the gameplay, for fit, crop, and half.
sfx beats come from Storydesk's trending sidebar (desk/ui/app.js): dragging a sound onto a footage timeline there writes
a hand flag noting which sound and when; copy that into an `sfx:<file>` beat line to actually mix it in.
cc comes from Storydesk's per-flag color-correction preset picker, which also lets you preview it instantly
before committing (desk/server.go's cc-preview action) -- CapCut by hand is still available as a fallback."""
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from storypipe import db
from storypipe.background import pick_music, probe_duration
from storypipe.clean import human
from storypipe.config import ROOT, done
from storypipe.render import thumbnail

KEYS = {"clip", "start", "end", "caption", "layout", "zoom", "image", "speed", "audio", "title", "cc", "size"}
BEAT_HOLD = 2.0
PAD = 44

# Keep in sync with desk/clips.go's CCPresets -- Go uses these for the instant cc-preview cut in Storydesk,
# this applies the same filter to the final render so the preview you saw is what actually gets published.
# ultra is the issue-10 grade, the CapCut pass: exposure slider at 10, deeper blacks,
# red saturation and blue highlights, then sharpen, clarity, and smart sharpen.
# format=gbrp is required: exposure emits float frames, and cas/unsharp blow out
# flat areas on that format.
CC_PRESETS = {
    "natural": "eq=contrast=1.08:brightness=0.02:saturation=1.05",
    "punchy": "eq=contrast=1.2:saturation=1.3:gamma=0.95",
    "warm": "eq=contrast=1.1:saturation=1.15,colorbalance=rs=0.08:gs=0.02:bs=-0.08",
    "ultra": "curves=preset=increase_contrast,exposure=exposure=0.10:black=0.04,selectivecolor=correction_method=absolute:reds=-0.35 0.05 0.25 0.04:whites=0.12 0 -0.2 0,format=gbrp,cas=strength=1,unsharp=7:7:0.9:7:7:0,unsharp=3:3:1.2:3:3:0",
}


def seconds(text):
    """'751.5', '12:31.5' or '1:02:03' -> seconds."""
    t = 0.0
    for part in str(text).strip().split(":"):
        t = t * 60 + float(part)
    return t


def parse(path):
    head, sep, body = Path(path).read_text().strip().partition("\n---")
    f = {}
    for line in head.splitlines():
        key, _, value = line.partition(":")
        if key.strip().lower() in KEYS:
            f[key.strip().lower()] = value.split("  #")[0].strip()
    missing = {"clip", "start", "end"} - f.keys()
    if missing:
        raise SystemExit(f"{path}: missing {', '.join(sorted(missing))}")
    clip = Path(f["clip"])
    meme = {
        "id": Path(path).stem,
        "clip": clip if clip.is_absolute() else ROOT / clip,
        "start": seconds(f["start"]),
        "end": seconds(f["end"]),
        "caption": human(f.get("caption", "")),
        "layout": f.get("layout", "fit").lower(),
        "zoom": float(f.get("zoom", 1)),
        "image": (ROOT / "images" / f["image"]) if f.get("image") else None,
        "speed": float(f.get("speed", 1)),
        "audio": f.get("audio", "game").lower(),
        "title": human(f.get("title") or f.get("caption", "")),
        "cc": f.get("cc", "").strip().lower(),
        "size": int(f["size"]) if f.get("size") else None,
        "beats": [],
        "sfx": [],
    }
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
    if not 0.5 <= meme["speed"] <= 2:
        raise SystemExit(f"{path}: speed must be 0.5-2")
    beats = []
    for line in body.splitlines():
        when, bar, text = line.partition("|")
        text = text.split("  #")[0].strip()
        if not bar or not text:
            continue
        a, _, b = when.strip().partition("-")
        t = seconds(a)
        if text.lower().startswith("sfx:"):
            name = text[4:].strip()
            sound = ROOT / "trending" / name
            if not sound.exists():
                raise SystemExit(f"{path}: sfx sound not found: {sound}")
            meme["sfx"].append((t, sound))
        else:
            beats.append((t, seconds(b) if b else None, human(text)))
    meme["duration"] = (meme["end"] - meme["start"]) / meme["speed"]
    # a beat lasts until its end, the next beat, or BEAT_HOLD seconds
    beats = sorted(beats)
    meme["beats"] = [(a, min(b or a + BEAT_HOLD, beats[i + 1][0] if i + 1 < len(beats) else 1e9,
                             meme["duration"]), t) for i, (a, b, t) in enumerate(beats)]
    return meme


def wrap(draw, text, font, max_w):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if line and draw.textlength(trial, font=font) > max_w:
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


def caption_png(cfg, meme, dest):
    """Full-frame transparent overlay: white text with a black stroke, in the upper portion."""
    W, H, mc = cfg["video"]["width"], cfg["video"]["height"], cfg["memes"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if meme["caption"]:
        draw = ImageDraw.Draw(img)
        size = meme["size"] or mc["size"]
        while True:
            font = ImageFont.truetype(mc["font"], size)
            lines = wrap(draw, meme["caption"], font, W - 2 * PAD)
            line_h = int(size * 1.22)
            # half stays at the configured size; fit and crop shrink so the block stays in the upper portion
            if meme["layout"] == "half" or line_h * len(lines) <= H * 0.30 or size <= 36:
                break
            size -= 4
        y = 60
        for line in lines:
            draw.text((W / 2, y), line, font=font, fill="white", anchor="ma",
                      stroke_width=max(4, size // 14), stroke_fill="black")
            y += line_h
    img.save(dest)


def beat_png(cfg, text, y, dest):
    W, H, mc = cfg["video"]["width"], cfg["video"]["height"], cfg["memes"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    size = mc["beat_size"]
    font = ImageFont.truetype(mc["beat_font"], size)
    while draw.textlength(text.upper(), font=font) > W - 2 * PAD and size > 48:
        size -= 8
        font = ImageFont.truetype(mc["beat_font"], size)
    draw.text((W / 2, y), text.upper(), font=font, fill="white", anchor="mm",
              stroke_width=max(6, size // 12), stroke_fill="black")
    img.save(dest)


def has_audio(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index",
                          "-of", "csv=p=0", str(path)], capture_output=True, text=True).stdout
    return bool(out.strip())


def src_size(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=True).stdout
    w, h = out.strip().split(",")[:2]
    return int(w), int(h)


def atempo(speed):
    return f"atempo={speed}," if speed != 1 else ""


def build_cmd(cfg, meme, d, out, src=(1920, 1080), game_audio=True, music=None):
    v, mc = cfg["video"], cfg["memes"]
    W, H, dur, sp = v["width"], v["height"], meme["duration"], meme["speed"]
    fg_h, fg_y = geometry(cfg, meme, *src)
    caption_png(cfg, meme, d / "caption.png")
    beat_y = (fg_y + fg_h + 200) if meme["layout"] == "fit" and fg_y + fg_h + 200 < H - 200 else int(H * 0.68)
    inputs = ["-ss", f"{meme['start']:.3f}", "-t", f"{meme['end'] - meme['start']:.3f}", "-i", str(meme["clip"]),
              "-loop", "1", "-i", str(d / "caption.png")]
    next_in = 2
    pre = f"[0:v]setpts=(PTS-STARTPTS)/{sp},fps={v['fps']},setsar=1"
    if meme["cc"]:
        pre += f",{CC_PRESETS[meme['cc']]}"
    zw = round(W * meme["zoom"] / 2) * 2
    zh = round(fg_h * meme["zoom"] / 2) * 2
    if meme["layout"] == "crop":
        graph = [f"{pre},crop=ih*{W}/{H}:ih,scale={W}:{H}:flags=lanczos[base]"]
    elif meme["layout"] == "half":
        img_idx = next_in
        next_in += 1
        inputs += ["-loop", "1", "-i", str(meme["image"])]
        graph = [
            f"{pre},scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={W}:{fg_h}[fg]",
            f"[{img_idx}:v]scale={W}:{H - fg_h}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H - fg_h},pad={W}:{H}:0:{fg_h}:color=black[imgpad]",
            "[imgpad][fg]overlay=0:0[base]",
        ]
    else:
        # fit: cover-crop the full frame (zoom crops the sides). The caption is overlaid on top.
        graph = [f"{pre},scale={zw}:{zh}:force_original_aspect_ratio=increase,crop={W}:{H}[base]"]
    graph.append("[base][1:v]overlay=0:0[v0]")
    last = "v0"
    for i, (a, b, text) in enumerate(meme["beats"], 1):
        beat_png(cfg, text, beat_y, d / f"beat{i}.png")
        inputs += ["-loop", "1", "-i", str(d / f"beat{i}.png")]
        graph.append(f"[{last}][{next_in}:v]overlay=0:0:enable='between(t,{a:.3f},{b:.3f})'[v{i}]")
        last = f"v{i}"
        next_in += 1
    game = f"[0:a]asetpts=PTS-STARTPTS,{atempo(sp)}loudnorm=I={mc['loudness']}:TP=-1.5:LRA=11[game]"
    if music:
        inputs += ["-stream_loop", "-1", "-ss", str(music["start"]), "-i", music["file"]]
        mus = cfg["music"]
        vol = 1.0 if not game_audio else mus["volume"] * 2
        graph.append(f"[{next_in}:a]asetpts=N/SR/TB,atrim=0:{dur:.3f},volume={vol},"
                     f"afade=t=out:st={max(0, dur - 1):.3f}:d=1[music]")
        next_in += 1
    beds = []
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
    for i, (t, path) in enumerate(meme["sfx"], 1):
        inputs += ["-i", str(path)]
        delay_ms = max(0, round(t * 1000))
        graph.append(f"[{next_in}:a]adelay={delay_ms}|{delay_ms},atrim=0:{dur:.3f}[sfx{i}]")
        beds.append(f"[sfx{i}]")
        next_in += 1
    graph.append(f"{''.join(beds)}amix=inputs={len(beds)}:duration=first:normalize=0[a]" if len(beds) > 1 else f"{beds[0]}anull[a]")
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
        "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(v["crf"]), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out),
    ]


def post_text(cfg, meme, music):
    parts = [meme["title"], cfg["memes"]["tags"]]
    if music:
        name = Path(music["file"]).name
        parts.append(cfg["music"].get("credits", {}).get(name) or f"Music: {Path(name).stem}")
    return "\n\n".join(p for p in parts if p) + "\n"


def run(cfg, path):
    meme = parse(path)
    if not meme["clip"].exists():
        raise SystemExit(f"{path}: clip not found: {meme['clip']}")
    if meme["end"] > probe_duration(meme["clip"]) + 0.5:
        raise SystemExit(f"{path}: end is past the end of {meme['clip'].name}")
    d = cfg["work_dir"] / "memes" / meme["id"]
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    game_audio = meme["audio"] in ("game", "both") and has_audio(meme["clip"])
    music = pick_music(cfg) if meme["audio"] in ("music", "both") else None
    out = d / "final.mp4"
    subprocess.run(build_cmd(cfg, meme, d, out, src_size(meme["clip"]), game_audio, music), check=True)
    review = cfg["review_dir"]
    review.mkdir(exist_ok=True)
    shutil.copy(out, review / f"{meme['id']}.mp4")
    first_beat = meme["beats"][0][0] + 0.3 if meme["beats"] else meme["duration"] / 2
    thumbnail(out, review / f"{meme['id']}.jpg", at=min(first_beat, meme["duration"] - 0.1))
    (review / f"{meme['id']}.txt").write_text(post_text(cfg, meme, music))
    db.upsert_item(cfg, meme["id"], kind="meme", status="rendered")
    print(f"meme: {meme['duration']:.1f}s -> {review / (meme['id'] + '.mp4')}")
    return meme["duration"]


def batch(cfg):
    files = sorted(f for f in cfg["memes_dir"].glob("*.md"))
    todo = [f for f in files if not done(cfg, f.stem)]
    print(f"memes: {len(todo)} new of {len(files)} in {cfg['memes_dir']}")
    results = []
    for i, f in enumerate(todo, 1):
        print(f"\n[{i}/{len(todo)}] {f.name}")
        try:
            results.append(f"  ok   {run(cfg, f):5.1f}s  {f.name}")
        except (Exception, SystemExit) as e:
            results.append(f"  FAIL         {f.name}: {e}")
    print("\nmemes done:\n" + "\n".join(results))
