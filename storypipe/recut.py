"""Assemble an ordered rough cut, timed subtitles and an editable Storydesk draft."""
import argparse
from itertools import groupby
import math
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from storypipe import config, meme, openshorts_recut as engine, projects, shorts, transcript


def whisper(data):
    segments = []
    for _, rows in groupby(data, key=lambda row: row[0]):
        words = [dict(start=a, end=b, word=text) for _, a, b, text in rows]
        segments.append(dict(words=words, start=words[0]["start"], end=words[-1]["end"],
                             text=" ".join(w["word"] for w in words)))
    return {"segments": segments}


def plan(cuts, data, duration, snap=False):
    source = whisper(data)
    edits = []
    for value in cuts:
        if value.startswith("@"):
            hits = list(transcript.matches(data, value[1:]))
            if len(hits) != 1:
                times = ", ".join(transcript.stamp(a) for a, _, _ in hits[:8])
                raise engine.RecutError(f"{value}: {len(hits)} matches. Specify a time range. {times}")
            a, b, _ = hits[0]
            start, end = a - 0.35, b + 0.45
        else:
            try:
                left, right = value.split("-", 1)
                start, end = meme.seconds(left), meme.seconds(right)
                if not left or not right or not all(map(math.isfinite, (start, end))):
                    raise ValueError
            except ValueError:
                raise engine.RecutError(f"Expected START-END or @phrase, got {value}")
        edits.append(dict(start=start, end=end))
    edits = engine.normalize_segments(edits, duration)
    if snap:
        adjusted = engine.snap_segments(edits, source, duration)
        edits = engine.normalize_segments(adjusted, duration)
    return edits, engine.virtual_transcript(source, edits)


def cues(timeline):
    for segment in timeline["segments"]:
        group = []
        for w in segment["words"]:
            if not w["word"].strip():
                continue
            if group and group[-1]["end"] > group[0]["start"] and (len(group) >= 4 or w["start"] - group[-1]["end"] > 0.55
                          or group[-1]["word"].endswith((".", "!", "?"))):
                yield group[0]["start"], group[-1]["end"], "".join(x["word"] for x in group).strip()
                group = []
            group.append(w)
        if group:
            end = group[-1]["end"]
            if end <= group[0]["start"]:
                end = min(segment["end"], group[0]["start"] + 0.35)
            yield group[0]["start"], end, "".join(x["word"] for x in group).strip()


def stamp(t):
    return "00:" + transcript.stamp(t).replace(".", ",")


def export(cfg, project, args, edits, timeline):
    stem = f"recut-{project.slug}-{args.name}"
    cuts = project.folder / "cuts"
    draft = project.folder / "memes" / f"{stem}.md"
    source = cuts / f"{stem}-source.mp4"
    subtitle = cuts / f"{stem}.srt"
    for dest in (draft, source, subtitle, cuts / f"{stem}.mp4"):
        if dest.exists():
            raise SystemExit(f"Preserved {dest}. Choose another --name.")
    cuts.mkdir(exist_ok=True)
    draft.parent.mkdir(exist_ok=True)
    duration = engine.total_duration(edits)
    body = (f"clip: {source.relative_to(cfg['root'])}\nstart: 0\nend: {duration:.3f}\n"
            f"caption: {args.caption}\nlayout: fit\naudio: game\n"
            f"mic: {'normal' if args.track == 2 else 'off'}\n---\n")
    srt = ""
    for i, (a, b, text) in enumerate(cues(timeline), 1):
        text = " ".join(text.split())
        srt += f"{i}\n{stamp(a)} --> {stamp(b)}\n{text}\n\n"
        if args.burn:
            # A transcript must never become a voice, reaction or sound command.
            body += f"{a:.3f}-{b:.3f} | {text.replace(':', '：')}\n"
    with TemporaryDirectory(dir=cuts) as temp:
        tmp = Path(temp) / "source.mp4"
        engine.run_cut_concat(str(project.video), edits, str(tmp), temp)
        if abs(meme.probe_duration(tmp) - duration) > 0.1 + 0.05 * len(edits):
            raise SystemExit("Unexpected joined duration. No draft saved.")
        os.link(tmp, source)
    if srt:
        with subtitle.open("x") as f:
            f.write(srt)
        print(subtitle)
    with draft.open("x") as f:
        f.write(body)
    print(draft)
    if args.preview:
        print(shorts.preview(cfg, draft))


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("project")
    p.add_argument("--cut", action="append", help="START-END or @phrase, repeat in playback order")
    p.add_argument("--name", help="save under this new name, omit to list timings only")
    p.add_argument("--track", type=int, choices=[1, 2], default=1)
    p.add_argument("--snap", action="store_true", help="adjust cuts to nearby words")
    p.add_argument("--burn", action="store_true", help="include editable subtitles in the draft")
    p.add_argument("--caption", default="")
    p.add_argument("--preview", action="store_true")
    args = p.parse_args(argv)
    if args.name is not None and not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,59}", args.name):
        p.error("Use a lowercase name with letters, numbers or hyphens.")
    if (args.name and not args.cut) or ((args.preview or args.burn) and not args.name):
        p.error("Use --cut and --name to export.")
    if "\n" in args.caption or "\r" in args.caption:
        p.error("Caption must fit on one line.")
    cfg = config.load()
    project = next((item for item in projects.load_all(cfg) if item.slug == args.project), None)
    if not project:
        p.error("Unknown project")
    tracks = meme.audio_track_count(project.video)
    if args.track == 2 and tracks < 2:
        p.error("Recording has no second audio track")
    data = transcript.words(project, args.track) if tracks else []
    duration = meme.probe_duration(project.video)
    if not args.cut:
        if not data:
            p.error("No speech detected. Specify --cut START-END.")
        for w in engine.build_transcript_windows(whisper(data), duration, 15, 3):
            print(f"{transcript.stamp(w['start'])}-{transcript.stamp(w['end'])}", w["text"])
        return
    try:
        edits, timeline = plan(args.cut, data, duration, args.snap)
    except engine.RecutError as error:
        p.error(str(error))
    for edit, segment in zip(edits, timeline["segments"]):
        print(f"{edit['start']:.3f}-{edit['end']:.3f} -> {segment['start']:.3f}", segment["text"])
    if args.name:
        export(cfg, project, args, edits, timeline)


if __name__ == "__main__":
    main()
