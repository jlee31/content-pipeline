"""Turn a spoken phrase, timestamp, or ranked scan into editable Storydesk clips."""
import argparse
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from storypipe import config, meme, projects, scan, transcript
from storypipe.openshorts_selection import dedupe_overlapping, snap_clip_to_words


def select(data, duration, moments, query=None, at=None):
    if query is not None:
        anchors = ((*match, None) for match in transcript.matches(data, query))
    elif at is not None:
        anchors = [(at, at, "manual", None)]
    else:
        anchors = [(m["peak"], m["peak"], m.get("category", "scan"), m.get("score", 0)) for m in moments]
    words = [{"s": a, "e": b} for _, a, b, _ in data]
    picks = []
    for a, b, note, score in anchors:
        if not 0 <= a <= b <= duration or a == duration:
            continue
        # Keep the requested phrase intact, including unusually long matches.
        length = min(duration, max(8, b - a + 4))
        start = max(0, min(a - 2, duration - length))
        end = start + length
        left, right = snap_clip_to_words(start, end, words, duration,
                                         min_duration=min(8, length), max_duration=max(20, length))
        if 0 <= left <= a and b <= right <= duration and right - left >= min(8, length):
            start, end = left, right
        if score is None:
            score = max((m.get("score", 0) for m in moments if start <= m["peak"] < end), default=0)
        picks.append(dict(start=start, end=end, predicted_score=score, note=note))
    return sorted(dedupe_overlapping(picks), key=lambda p: -p["predicted_score"])


def save(cfg, project, pick, track, caption):
    start, end = pick["start"], pick["end"]
    stem = f"os-{project.slug}-{round(start * 1000)}-{round(end * 1000)}-t{track}"
    path = project.folder / "memes" / f"{stem}.md"
    path.parent.mkdir(exist_ok=True)
    body = (f"clip: {project.video.relative_to(cfg['root'])}\nstart: {start:.3f}\nend: {end:.3f}\n"
            f"caption: {caption}\nlayout: fit\naudio: game\nmic: {'normal' if track == 2 else 'off'}\n---\n")
    try:
        with path.open("x") as f:
            f.write(body)
    except FileExistsError:
        if path.read_text() != body:
            raise SystemExit(f"Preserved existing edits in {path}. Use Storydesk to render that draft.")
    return path


def preview(cfg, path):
    parsed = meme.parse(path, cfg)
    video = parsed["clip"]
    out = path.parent.parent / "cuts" / (path.stem + ".mp4")
    out.parent.mkdir(exist_ok=True)
    if out.exists():
        raise SystemExit(f"Preview already exists: {out}")
    local = {**cfg, "memes": {**cfg["memes"], "encoder": "software"}}
    with TemporaryDirectory(dir=out.parent) as folder:
        work = Path(folder)
        tmp = work / "preview.mp4"
        subprocess.run(meme.build_cmd(local, parsed, work, tmp, meme.src_size(video),
                                      game_audio=meme.audio_track_count(video) > 0), check=True)
        if abs(meme.probe_duration(tmp) - parsed["duration"]) > 0.15:
            raise SystemExit("Incomplete preview. Check the source timestamps.")
        os.link(tmp, out)
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project", help="project slug")
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--query", help="spoken phrase")
    mode.add_argument("--at", type=meme.seconds, help="payoff time, seconds or m:ss")
    p.add_argument("--track", choices=[1, 2], type=int, default=1)
    p.add_argument("--limit", type=int, default=1)
    p.add_argument("--caption", default="")
    p.add_argument("--save", action="store_true", help="create Clip to Edit drafts")
    p.add_argument("--preview", action="store_true", help="save drafts and vertical MP4s in cuts/")
    args = p.parse_args(argv)
    if args.limit < 1 or "\n" in args.caption or "\r" in args.caption:
        p.error("Use a positive limit and a single-line caption.")
    cfg = config.load()
    project = next((item for item in projects.load_all(cfg) if item.slug == args.project), None)
    if not project:
        p.error("Unknown project. See python -m storypipe project list")
    moments = (scan.load(cfg, project.video) or {}).get("moments", [])
    if not moments and args.query is None and args.at is None:
        p.error("No current scan picks. Scan the recording or specify --query or --at.")
    tracks = meme.audio_track_count(project.video)
    if args.track > tracks and (args.query is not None or args.track == 2):
        p.error("The requested audio track is missing.")
    data = transcript.words(project, args.track) if tracks else []
    picks = select(data, meme.probe_duration(project.video), moments, args.query, args.at)
    if not picks:
        p.error("No matching time or speech in this recording.")
    for pick in picks[:args.limit]:
        print(transcript.stamp(pick["start"]), transcript.stamp(pick["end"]), pick["note"])
        if args.save or args.preview:
            path = save(cfg, project, pick, args.track, args.caption)
            print(path)
            if args.preview:
                print(preview(cfg, path))


if __name__ == "__main__":
    main()
