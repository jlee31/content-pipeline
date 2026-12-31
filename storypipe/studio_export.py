"""Turn a validated sequence into one editor draft or a disposable, local preview."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from storypipe import meme, openshorts_recut as engine, recut, short_motion, short_render


def one_line(value, limit):
    if not isinstance(value, str) or len(value) > limit or len(value.splitlines()) > 1 or any(
            c in value for c in ("\n", "\r", "\0")):
        raise ValueError(f"Use a single line of at most {limit} characters.")
    return " ".join(value.split())


def timed_words(timeline):
    """Whisper sometimes assigns several tokens the same instant. Render them as one unit."""
    for segment in timeline["segments"]:
        pending = []
        for word in segment["words"]:
            pending.append(word)
            if word["end"] > pending[0]["start"]:
                yield pending[0]["start"], word["end"], " ".join(w["word"].strip() for w in pending)
                pending = []
        if pending:
            a = pending[0]["start"]
            b = min(a + .35, segment["end"])
            if a < b:
                yield a, b, " ".join(w["word"].strip() for w in pending)


def design(project, spec, edits, timeline, track, tracks):
    duration = engine.total_duration(edits)
    frame = spec.get("frame", "center")
    style = spec.get("subtitles", "off")
    badge = spec.get("captionStyle", "auto")
    grade = spec.get("cc", "")
    if frame not in short_render.FRAMES or style not in short_render.STYLES:
        raise ValueError("Choose a valid framing and subtitle style.")
    if badge not in meme.CAPTION_STYLES or (grade != "" and grade not in meme.CC_PRESETS):
        raise ValueError("Choose a valid caption style and color preset.")
    lines = [f"caption: {one_line(spec.get('caption', ''), 140)}", f"caption_style: {badge}",
             "layout: fit", f"frame: {frame}", f"subtitles: {style}", "audio: game",
             "mic: normal" if track == 2 else "mic: off"]
    if grade:
        lines.append(f"cc: {grade}")
    lines.append("---")
    if style != "off":
        for a, b, text in timed_words(timeline):
            lines.append(f"{a:.3f}-{b:.3f} | sub: {one_line(text, 500)}")
    raw = spec.get("effects", [])
    if not isinstance(raw, list) or len(raw) > 12:
        raise ValueError("Choose at most twelve effects.")
    item = dict(effects=[], subwords=[], duration=duration)
    for effect in raw:
        if not isinstance(effect, dict) or effect.get("type") not in short_render.effects.EFFECT_LIMITS:
            raise ValueError("Choose a valid effect.")
        short_render.add_cue(item, float(effect["start"]), float(effect["end"]),
                             f"fx:{effect['type']} {effect.get('strength', 0)}")
    short_render.validate(item)
    fx = item["effects"]
    if spec.get("autoPunch") and tracks:
        for peak in short_motion.impacts(project.video, edits, track):
            start, end = max(0, peak - .1), min(peak + .75, duration)
            if len(fx) >= 12 or end - start < .2:
                continue
            if any(short_render.effects.EFFECT_LIMITS[f["type"]]["zoom"] and
                   f["start"] < end and f["end"] > start for f in fx):
                continue
            fx.append(dict(type="punch_in", start=start, end=end, strength=.09))
    for f in fx:
        lines.append(f"{f['start']:.3f}-{f['end']:.3f} | fx:{f['type']} {f['strength']:.4f}")
    return "\n".join(lines) + "\n", fx


def body(cfg, source, edits, design):
    start = edits[0]["start"] if len(edits) == 1 else 0
    end = start + engine.total_duration(edits)
    return f"clip: {source.relative_to(cfg['root'])}\nstart: {start:.3f}\nend: {end:.3f}\n{design}"


def _joined(project, edits, tmp, fast):
    if len(edits) == 1:
        return project.video

    def proxy(command):
        if "-c:v" in command:
            at = command.index("-c:v")
            command[at:at] = ["-vf", "scale=w='min(960,iw)':h=-2"]
            command[command.index("-preset")+1] = "ultrafast"
        engine._run_ffmpeg(command)

    source = tmp / "joined.mp4"
    engine.run_cut_concat(str(project.video), edits, str(source), str(tmp), runner=proxy if fast else None)
    if abs(meme.probe_duration(source) - engine.total_duration(edits)) > .1 + .05 * len(edits):
        raise ValueError("The joined video has an unexpected duration.")
    return source


def preview(cfg, project, edits, design, source_key):
    # The identity covers both the underlying media and everything baked into the draft.
    key = json.dumps([2, project.slug, source_key, edits, design, cfg["video"], cfg["memes"]["size"]],
                     sort_keys=True, default=str)
    digest = hashlib.sha256(key.encode()).hexdigest()[:24]
    folder = cfg["work_dir"] / "meme-preview"
    folder.mkdir(parents=True, exist_ok=True)
    out = folder / f"studio-{digest}.mp4"
    if not out.is_file():
        with TemporaryDirectory(dir=folder) as temp:
            tmp = Path(temp)
            source = _joined(project, edits, tmp, fast=True)
            draft = tmp / "preview.md"
            draft.write_text(body(cfg, source, edits, design))
            item = meme.parse(draft, cfg)
            width = min(540, cfg["video"]["width"])
            ratio = width / cfg["video"]["width"]
            local = {**cfg, "memes": dict(cfg["memes"], encoder="software", size=round(cfg["memes"]["size"] * ratio)),
                     "video": dict(cfg["video"], width=width, height=round(cfg["video"]["height"] * ratio), crf=21)}
            mp4 = tmp / "quick.mp4"
            cmd = meme.build_cmd(local, item, tmp, mp4, meme.src_size(source),
                                 game_audio=meme.audio_track_count(source) > 0)
            cmd[cmd.index("-preset")+1] = "veryfast"
            subprocess.run(cmd, check=True, timeout=900)
            if abs(meme.probe_duration(mp4) - item["duration"]) > .15:
                raise ValueError("Incomplete preview. Check the selected ranges.")
            mp4.replace(out)
    return str(out.relative_to(cfg["root"]))


NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,59}")
EDIT_FIELDS = ("name", "track", "source", "corrections", "cuts", "frame", "subtitles",
               "cc", "caption", "captionStyle", "autoPunch", "effects")


def recipe(spec, draft, words):
    """Keep the original timeline separate from the editable, flattened meme."""
    edit = {k: spec[k] for k in EDIT_FIELDS if k in spec}
    return json.dumps(dict(version=1, edit=edit, draftHash=hashlib.sha256(draft).hexdigest(),
                           transcriptHash=word_key(words)), ensure_ascii=False, allow_nan=False)


def word_key(words):
    return hashlib.sha256(json.dumps(words, ensure_ascii=False).encode()).hexdigest()


def reopen(project, stem):
    prefix = f"studio-{project.slug}-"
    if not isinstance(stem, str) or not stem.startswith(prefix) or not NAME.fullmatch(stem[len(prefix):]):
        raise ValueError("Choose a saved Studio edit in this project.")
    path = project.folder / "cuts" / (stem + ".studio.json")
    draft = project.folder / "memes" / (stem + ".md")
    if any(p.is_symlink() or not p.is_file() for p in (path, draft)) or path.stat().st_size > 2_000_000:
        raise ValueError("The saved Studio edit is missing. Keep its cuts folder with the recording.")
    saved = json.loads(path.read_text())
    if not isinstance(saved, dict) or saved.get("version") != 1 or not isinstance(saved.get("edit"), dict):
        raise ValueError("Cannot open this Studio edit version.")
    edit = {k: v for k, v in saved["edit"].items() if k in EDIT_FIELDS}
    if edit.get("name") != stem[len(prefix):] or not edit.get("source"):
        raise ValueError("This Studio edit belongs to a different draft.")
    changed = hashlib.sha256(draft.read_bytes()).hexdigest() != saved.get("draftHash")
    return edit, changed, saved.get("transcriptHash")


def save(cfg, project, edits, timeline, design, spec, words):
    name = spec.get("name", "")
    if not isinstance(name, str) or not NAME.fullmatch(name):
        raise ValueError("Use a name with 1–60 lowercase letters, numbers or hyphens.")
    stem = f"studio-{project.slug}-{name}"
    cuts = project.folder / "cuts"
    draft = project.folder / "memes" / (stem + ".md")
    source = project.video if len(edits) == 1 else cuts / (stem + "-source.mp4")
    srt = cuts / (stem + ".srt")
    sidecar = cuts / (stem + ".studio.json")
    if any(p.exists() for p in (draft, srt, sidecar, cfg["review_dir"] / (stem + ".mp4"))) or (
            source != project.video and source.exists()):
        raise ValueError("This name already exists. Choose a new name to preserve the earlier edit.")
    subtitles = "".join(f"{i}\n{recut.stamp(a)} --> {recut.stamp(b)}\n{text}\n\n"
                        for i, (a, b, text) in enumerate(recut.cues(timeline), 1))
    with TemporaryDirectory(dir=project.folder) as temp:
        tmp = Path(temp)
        proposal = tmp / "edit.md"
        proposal.write_text(body(cfg, source, edits, design))
        meme.parse(proposal, cfg)
        record = tmp / "timeline.json"
        record.write_text(recipe(spec, proposal.read_bytes(), words))
        joined = _joined(project, edits, tmp, fast=False)
        outputs = [(record, sidecar)]
        if joined != project.video:
            outputs.append((joined, source))
        if subtitles:
            (tmp / "words.srt").write_text(subtitles)
            outputs.append((tmp / "words.srt", srt))
        outputs.append((proposal, draft))  # Publish the draft last, when all media is present.
        created = []
        try:
            for origin, dest in outputs:
                dest.parent.mkdir(exist_ok=True)
                os.link(origin, dest)
                created.append((origin, dest))
        except OSError:
            for origin, dest in created:
                if dest.exists() and origin.samefile(dest):
                    dest.unlink()
            raise
    return {"draft": stem, "srt": str(srt.relative_to(cfg["root"])) if subtitles else ""}
