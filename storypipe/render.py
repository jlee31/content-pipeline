"""Stage 6: background + voice + card + captions -> final.mp4, copied to output/review/."""
import shutil
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageStat

from storypipe import db
from storypipe.background import probe_duration
from storypipe.captions import BOX_H
from storypipe.clean import human
from storypipe.config import read_json

# Mean under this is a black gap or a WASTED card; stddev under this is a flat menu or loading frame.
_THUMB_MIN_LUMA = 28
_THUMB_MIN_STD = 8


def build_cmd(cfg, d, out):
    bg = read_json(d / "bg.json")
    words = read_json(d / "words.json")
    v = cfg["video"]
    W, H, dur = v["width"], v["height"], words["duration"]
    cap_y = int(H * cfg["captions"]["y"] - BOX_H / 2)
    card_end = words["title_end"]

    graph = [
        f"[0:v]crop=ih*{W}/{H}:ih,scale={W}:{H}:flags=lanczos,unsharp=5:5:0.5,fps={v['fps']},setsar=1[bg]",
        f"[1:v]fps={v['fps']},format=rgba[cap]",
        "[bg][cap]overlay=0:%d:eof_action=pass[withcap]" % cap_y,
        f"[withcap][2:v]overlay=(W-w)/2:(H-h)/2-80:enable='lt(t,{card_end})'[v]",
    ]
    music_in, audio_out = [], "3:a"
    m = bg.get("music")
    if m:
        mc = cfg["music"]
        music_in = ["-stream_loop", "-1", "-ss", str(m["start"]), "-i", m["file"]]
        graph += [
            f"[4:a]asetpts=N/SR/TB,atrim=0:{dur:.3f},volume={mc['volume']},afade=t=in:d={mc['fade_in']},"
            f"afade=t=out:st={max(0, dur - mc['fade_out']):.3f}:d={mc['fade_out']}[music]",
            "[3:a][music]amix=inputs=2:duration=first:normalize=0[a]",
        ]
        audio_out = "[a]"
    return [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-ss", str(bg["start"]), "-t", f"{dur:.3f}", "-i", bg["file"],
        "-f", "concat", "-safe", "0", "-i", str(d / "captions" / "list.txt"),
        "-loop", "1", "-i", str(d / "card.png"),
        "-i", str(d / "voice.wav"),
        *music_in,
        "-filter_complex", ";".join(graph),
        "-map", "[v]", "-map", audio_out,
        "-c:v", "libx264", "-preset", "slow", "-crf", str(v["crf"]), "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
        "-t", f"{dur:.3f}", "-movflags", "+faststart",
        str(out),
    ]


def post_text(cfg, story, music):
    tags = "#reddit #redditstories #storytime" + (f" #{story['subreddit'].lower()}" if story["subreddit"] else "")
    title = human(story["title"])
    if part := story.get("part"):
        title += f" (Part {part.split('/')[0].strip()})"
    parts = [title, tags]
    if story["url"]:
        parts.append(f"Source: {story['url']}")
    if music:
        name = Path(music["file"]).name
        parts.append(cfg["music"].get("credits", {}).get(name) or f"Music: {Path(name).stem}")
    return "\n\n".join(parts) + "\n"


def thumbnail(video, dest, at):
    """Cover image near `at`: the brightest sample that isn't near-black or flat. Falls back to `at`."""
    dur = probe_duration(video)
    last = max(dur - 0.05, 0.0)
    times = []
    for off in (0.0, -0.75, 0.75, -1.5, 1.5, 2.4):
        t = min(max(float(at) + off, 0.0), last)
        if all(abs(t - prev) >= 0.2 for prev in times):
            times.append(t)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        cmd = ["ffmpeg", "-y", "-v", "error"]
        for t in times:
            cmd += ["-ss", f"{t:.3f}", "-i", str(video)]
        frames = []
        for i in range(len(times)):
            frame = tmp / f"{i}.jpg"
            frames.append(frame)
            cmd += ["-map", f"{i}:v:0", "-frames:v", "1", "-q:v", "2", str(frame)]
        subprocess.run(cmd, check=True)
        scored = []
        for t, frame in zip(times, frames):
            with Image.open(frame) as im:
                stat = ImageStat.Stat(im.convert("L"))
            scored.append((stat.mean[0], stat.stddev[0], t, frame))
        live = [s for s in scored if s[0] >= _THUMB_MIN_LUMA and s[1] >= _THUMB_MIN_STD]
        pick = max(live, key=lambda s: s[0]) if live else min(scored, key=lambda s: abs(s[2] - at))
        shutil.copy(pick[3], dest)


def run(cfg, d):
    out = d / "final.mp4"
    subprocess.run(build_cmd(cfg, d, out), check=True)
    story = read_json(d / "story.json")
    review = cfg["review_dir"]
    review.mkdir(exist_ok=True)
    shutil.copy(out, review / f"{d.name}.mp4")
    thumbnail(out, review / f"{d.name}.jpg", at=min(1.0, read_json(d / "words.json")["title_end"] / 2))
    (review / f"{d.name}.txt").write_text(post_text(cfg, story, read_json(d / "bg.json").get("music")))
    db.upsert_item(cfg, d.name, kind="story", status="rendered")
    print(f"render: {out}\nreview copy: {review / (d.name + '.mp4')} (+ .jpg thumbnail, .txt caption)")
