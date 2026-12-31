"""Local Storydesk Studio worker. One validated request on stdin, one result on stdout."""
import contextlib
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

from storypipe import (config, llm, meme, openshorts_recut as engine, projects, recut,
                       scan, short_motion, studio_export, studio_rank, transcript)


def scene_index(project, source, duration, refresh):
    path = project.folder / "scan" / "studio-scenes.tsv"
    if refresh:
        times = short_motion.scenes(project.video, duration)
        path.parent.mkdir(exist_ok=True)
        with TemporaryDirectory(dir=path.parent) as tmp:
            out = Path(tmp) / "shots.tsv"
            out.write_text(source + "\n" + "".join(f"{t}\n" for t in times))
            out.replace(path)
        return times
    if path.is_file():
        lines = path.read_text().splitlines()
        if lines and lines[0] == source:
            return [float(x) for x in lines[1:]]
    return None


def corrected(data, replacements, times, duration):
    if not isinstance(replacements, dict) or not isinstance(times, dict):
        raise ValueError("Invalid transcript edits.")
    result = list(data)
    for index in replacements.keys() | times.keys():
        if not isinstance(index, str) or not index.isdecimal() or str(int(index)) != index or int(index) >= len(data):
            raise ValueError("Word no longer exists. Reopen the recording.")
        i = int(index)
        group, start, end, text = data[i]
        if index in times:
            span = times[index]
            if (not isinstance(span, list) or len(span) != 2
                    or not all(type(x) in (float, int) and math.isfinite(x) for x in span)
                    or not 0 <= span[0] < span[1] <= duration):
                raise ValueError("Choose a word range inside the recording.")
            start, end = span
        if index in replacements:
            text = studio_export.one_line(replacements[index], 90)
        result[i] = (group, start, end, text)
    kept = [i for i, row in enumerate(result) if row[3]]
    for prev, i in zip(kept, kept[1:]):
        if (str(i) in times or str(prev) in times) and result[prev][2] > result[i][1] + .001:
            raise ValueError("Word timing overlaps another word. Adjust the neighboring word first.")
    return [result[i] for i in kept]


def prepare(spec, data, duration):
    raw = spec.get("cuts")
    if not isinstance(raw, list) or any(
            not isinstance(s, dict) or not all(type(s.get(k)) in (int, float) and math.isfinite(s[k])
                                               for k in ("start", "end")) for s in raw):
        raise ValueError("Supply start and end times for each cut.")
    edits = engine.normalize_segments(raw, duration)
    source = recut.whisper(data)
    if spec.get("snap"):
        edits = engine.normalize_segments(engine.snap_segments(edits, source, duration), duration)
    return edits, engine.virtual_transcript(source, edits)


def request(cfg, project, operation, spec):
    if not isinstance(spec, dict):
        raise ValueError("Invalid studio request.")
    for directory in ("scan", "cuts", "memes"):
        if (project.folder / directory).is_symlink():
            raise ValueError("Studio needs project-local media folders.")
    resume = operation == "open" and "draft" in spec
    if resume:
        spec, changed, signature = studio_export.reopen(project, spec["draft"])
    track = spec.get("track", 1)
    video = project.video
    tracks = meme.audio_track_count(video)
    if type(track) is not int or track not in (1, 2) or track > max(1, tracks):
        raise ValueError("That audio track is missing.")
    source = hashlib.sha256(repr(transcript.cache_info(project, track)[1]).encode()).hexdigest()[:20]
    if spec.get("source", source) != source:
        raise ValueError("The recording changed. Reopen Studio before editing.")
    duration = meme.probe_duration(video)
    if operation == "transcribe":
        if not tracks:
            raise ValueError("No audio track to transcribe.")
        data = transcript.words(project, track, force=spec.get("refresh") is True)
    else:
        data = transcript.cached(project, track) if tracks else None
        wanted = signature if resume else spec.get("transcriptId")
        if wanted and wanted != transcript.word_key([]) and wanted != transcript.word_key(data or []):
            previous = transcript.cached(project, track, wanted)
            if previous is None or transcript.word_key(previous) != wanted:
                raise ValueError("The original transcript is missing. Keep the project's scan folder with its edits.")
            data = previous
    ready = data is not None
    original = data or []
    data = corrected(original, spec.get("corrections", {}), spec.get("wordTimes", {}), duration)
    if operation in ("open", "transcribe", "scenes", "rank", "hooks"):
        moments = (scan.load(cfg, video) or {}).get("moments", [])
        scenes = scene_index(project, source, duration, operation == "scenes")
        route = studio_rank.route(cfg)
        provider = llm.label(cfg, "automemes", route)
        if operation in ("rank", "hooks") and provider != spec.get("provider"):
            raise ValueError("AI provider changed. Reopen Studio to verify the provider.")
        if operation == "hooks":
            edits, _ = prepare(spec, data, duration)
            return {"hooks": studio_rank.hooks(cfg, edits, data, moments, route)}
        picks = studio_rank.candidates(data, duration, moments, scenes or [])
        if operation == "rank":
            return {"picks": studio_rank.rank(cfg, picks, route)}
        info = dict(tracks=tracks, duration=duration, source=source, ready=ready, words=original,
                    transcriptId=transcript.word_key(original),
                    scanned=scenes is not None, scenes=scenes or [], picks=picks, provider=provider)
        if resume:
            edits, timeline = prepare(spec, data, duration)
            # Validate local files like a new edit before giving their values to WebKit.
            studio_export.design(project, {**spec, "autoPunch": False}, edits, timeline, track, tracks)
            info.update(edit={**spec, "cuts": edits}, changed=changed)
        return info
    if operation not in ("preview", "save", "snap"):
        raise ValueError("Unknown Studio action.")
    edits, timeline = prepare(spec, data, duration)
    result = dict(cuts=edits, duration=engine.total_duration(edits))
    if operation == "snap":
        return result
    design, fx = studio_export.design(project, spec, edits, timeline, track, tracks)
    if operation == "preview":
        result["video"] = studio_export.preview(cfg, project, edits, design, source)
    else:
        record = {**spec, "cuts": edits, "track": track, "source": source}
        result.update(studio_export.save(cfg, project, edits, timeline, design, record, original))
    return dict(result, effects=fx)


def main():
    cfg = config.load()
    operation, rel = sys.argv[1:]
    video = cfg["root"] / rel
    project = projects.of_video(cfg, video)
    if not project or project.video != video or not video.is_file():
        raise SystemExit("Select an existing project recording.")
    try:
        with contextlib.redirect_stdout(sys.stderr):
            result = request(cfg, project, operation, json.load(sys.stdin))
        print(json.dumps(result, allow_nan=False))
    except (ValueError, KeyError, TypeError, RuntimeError, OSError, subprocess.SubprocessError) as exc:
        raise SystemExit(str(exc) or "Studio request failed.") from None


if __name__ == "__main__":
    main()
