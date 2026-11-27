"""Captioned gameplay clips: memes/<name>.md -> review/<name>.mp4|.jpg|.txt

    clip: videos/gta6/2026-11-20 21-04-11.mkv
    start: 12:31.5
    end: 12:44
    caption: when the cop says pull over but you just stole a jet
    layout: fit        # fit (default): gameplay band over a blurred copy | crop: full-screen center crop
    zoom: 1.2          # fit only: >1 crops the sides so the gameplay is bigger
    speed: 1           # 0.5-2
    audio: game        # game (default) | music | both
    title: post text (defaults to the caption)
    ---
    3.5 | WAIT FOR IT          # punchline text over the clip at 3.5s (output time) for 2s
    8-10 | BRO WHAT            # ...or from 8s to 10s

The caption is drawn black-on-white above the gameplay (classic meme layout)."""
import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from storypipe import db, trending
from storypipe.background import pick_music, probe_duration
from storypipe.clean import human
from storypipe.config import ROOT, done
from storypipe.render import thumbnail

KEYS = {"clip", "start", "end", "caption", "layout", "zoom", "speed", "audio", "title"}
BEAT_HOLD = 2.0
PAD = 44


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
        "speed": float(f.get("speed", 1)),
        "audio": f.get("audio", "game").lower(),
        "title": human(f.get("title") or f.get("caption", "")),
        "beats": [],
    }
    if meme["end"] <= meme["start"]:
        raise SystemExit(f"{path}: end must be after start")
    if not 0.5 <= meme["speed"] <= 2:
        raise SystemExit(f"{path}: speed must be 0.5-2")
    for line in body.splitlines():
        when, bar, text = line.partition("|")
        if not bar or not text.strip():
            continue
        a, _, b = when.strip().partition("-")
        meme["beats"].append((seconds(a), seconds(b) if b else None, human(text.split("  #")[0].strip())))
    meme["duration"] = (meme["end"] - meme["start"]) / meme["speed"]
    # a beat lasts until its end, the next beat, or BEAT_HOLD seconds
    beats = sorted(meme["beats"])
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
    W, H = cfg["video"]["width"], cfg["video"]["height"]
    if meme["layout"] == "crop":
        return H, 0
    fg_h = round(W * meme["zoom"] * src_h / src_w / 2) * 2
    return fg_h, (H - fg_h) // 2 + 120


def caption_png(cfg, meme, fg_y, dest):
    """Full-frame transparent overlay: white caption box sitting on top of the gameplay."""
    W, H, mc = cfg["video"]["width"], cfg["video"]["height"], cfg["memes"]
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    if meme["caption"]:
        draw = ImageDraw.Draw(img)
        size = mc["size"]
        while True:
            font = ImageFont.truetype(mc["font"], size)
            lines = wrap(draw, meme["caption"], font, W - 2 * PAD)
            line_h = int(size * 1.22)
            box_h = line_h * len(lines) + 2 * PAD
            top = fg_y - box_h if meme["layout"] == "fit" else int(H * 0.12)
            if top >= 80 or size <= 36:
                break
            size -= 4
        if meme["layout"] == "fit":
            draw.rectangle((0, top, W, fg_y), fill="white")
        else:
            draw.rounded_rectangle((PAD // 2, top, W - PAD // 2, top + box_h), radius=28, fill="white")
        y = top + PAD
        for line in lines:
            draw.text((W / 2, y), line, font=font, fill="black", anchor="ma")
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
    caption_png(cfg, meme, fg_y, d / "caption.png")
    beat_y = (fg_y + fg_h + 200) if meme["layout"] == "fit" and fg_y + fg_h + 200 < H - 200 else int(H * 0.68)
    inputs = ["-ss", f"{meme['start']:.3f}", "-t", f"{meme['end'] - meme['start']:.3f}", "-i", str(meme["clip"]),
              "-loop", "1", "-i", str(d / "caption.png")]
    pre = f"[0:v]setpts=(PTS-STARTPTS)/{sp},fps={v['fps']},setsar=1"
    if meme["layout"] == "crop":
        graph = [f"{pre},crop=ih*{W}/{H}:ih,scale={W}:{H}:flags=lanczos[base]"]
    else:
        graph = [
            f"{pre},split[a][b]",
            # blur a small copy then scale up: same look, far cheaper than blurring at full size
            f"[a]scale={W // 4}:{H // 4}:force_original_aspect_ratio=increase,crop={W // 4}:{H // 4},"
            f"boxblur=12:2,eq=brightness=-0.12,scale={W}:{H}[bgv]",
            f"[b]scale={round(W * meme['zoom'] / 2) * 2}:{fg_h}:flags=lanczos,crop={W}:{fg_h}[fg]",
            f"[bgv][fg]overlay=0:{fg_y}[base]",
        ]
    graph.append("[base][1:v]overlay=0:0[v0]")
    last = "v0"
    for i, (a, b, text) in enumerate(meme["beats"], 1):
        beat_png(cfg, text, beat_y, d / f"beat{i}.png")
        inputs += ["-loop", "1", "-i", str(d / f"beat{i}.png")]
        graph.append(f"[{last}][{i + 1}:v]overlay=0:0:enable='between(t,{a:.3f},{b:.3f})'[v{i}]")
        last = f"v{i}"

    n_in = 2 + len(meme["beats"])
    game = f"[0:a]asetpts=PTS-STARTPTS,{atempo(sp)}loudnorm=I={mc['loudness']}:TP=-1.5:LRA=11[game]"
    if music:
        inputs += ["-stream_loop", "-1", "-ss", str(music["start"]), "-i", music["file"]]
        mus = cfg["music"]
        vol = 1.0 if not game_audio else mus["volume"] * 2
        graph.append(f"[{n_in}:a]asetpts=N/SR/TB,atrim=0:{dur:.3f},volume={vol},"
                     f"afade=t=out:st={max(0, dur - 1):.3f}:d=1[music]")
    beds = []
    if game_audio:
        graph.append(game)
        beds.append("[game]")
    if music:
        beds.append("[music]")
    if not beds:
        inputs += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo"]
        graph.append(f"[{n_in}:a]anull[silence]")
        beds.append("[silence]")
    graph.append(f"{''.join(beds)}amix=inputs=2:duration=first:normalize=0[a]" if len(beds) > 1 else f"{beds[0]}anull[a]")
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
        "-filter_complex", ";".join(graph), "-map", f"[{last}]", "-map", "[a]",
        "-c:v", "libx264", "-preset", "medium", "-crf", str(v["crf"]), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{dur:.3f}", "-movflags", "+faststart", str(out),
    ]


def post_text(cfg, meme, music):
    cap = (cfg.get("trending") or {}).get("max_tags", 8)
    tags = trending.merge_tags(cfg["memes"]["tags"], trending.youtube_trending(cfg, "gta"), cap)
    parts = [meme["title"], tags]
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
