"""Plan frame-aligned Storydesk layers independently of a live editor."""
import json
import subprocess
from pathlib import Path

from storypipe import editor, meme


def plan(cfg, meme_path, draft=None):
    path = Path(meme_path).resolve()
    text = path.read_text() if draft is None else draft
    folder = cfg["work_dir"] / "editor-export" / path.stem / "layers"
    folder.mkdir(parents=True, exist_ok=True)
    with editor.snapshot(cfg, path, text) as (temp, key):
        if (parts := meme.compilation_parts(temp)) is not None:
            meme.join_parts(cfg, temp, parts, folder / key)
            text = temp.read_text()
        item = meme.parse(temp, cfg)
    item["id"] = path.stem
    fps, dur = 60, item["duration"]
    video = cfg["video"]
    height = video["height"]
    h, y = meme.geometry(cfg, item, *meme.src_size(item["clip"]))
    beat_y = y + h + 200 if item["layout"] == "fit" and y + h + 200 < height - 200 else int(height * .68)
    overlays, audio = [], []

    def frame(t):
        return round(min(dur, max(t, 0)) * fps)

    def image(kind, a, b, draw, *args):
        png = folder / f"{key}-{kind}-{len(overlays)}.png"
        draw(cfg, *args, png)
        layer = dict(png=str(png), start=frame(a), end=frame(b), track="sd:" + kind)
        overlays.append(layer)
        return layer

    if item["caption"]:
        image("caption", 0, item.get("caption_seconds", dur), meme.caption_png, item, y)
    if item["dialogue"]:
        from storypipe import dialogue
        speech = folder / f"{key}-dialogue.wav"
        for a, b, speaker, line in dialogue.synthesize(cfg, item["dialogue"], dur, speech):
            image("dialogue", a, b, meme.dialogue_png, speaker, line)
        if item["voices"] == "on":
            audio.append(dict(path=str(speech), start=0, end=frame(dur), gain=10**.4, track="sd:voices"))
    for a, b, line in item["beats"]:
        image("beat", a, b, meme.beat_png, line, beat_y)
    reveals = iter(meme.edit_frames(item["edits"]))
    for a, b, line in item["edits"]:
        frames = []
        for _ in line.split():
            start, end, shown, label, ghost = next(reveals)
            png = folder / f"{key}-edit-{len(overlays)}-{shown}.png"
            meme.edit_png(cfg, label, shown, ghost, png)
            frames.append(dict(png=str(png), start=frame(start), end=frame(end)))
        overlays.append(dict(png=frames[-1]["png"], start=frame(a), end=frame(b), track="sd:edit", frames=frames))
    for t, sound in item["sfx"]:
        audio.append(dict(path=str(sound), start=frame(t), end=frame(t + meme.media_duration(sound)),
                          gain=.42, track="sd:sfx"))
    if item["sound"]:
        sound = item["sound"]
        offset = item["drop"] - sound["drop"]
        audio.append(dict(path=str(sound["file"]), start=frame(offset), offset=round(max(0, -offset)*fps),
                          end=frame(offset + meme.media_duration(sound["file"])), gain=1, track="sd:sound"))
    base = dict(path=str(item["clip"]), source=[item["start"], item["end"]], speed=item["speed"],
                transform={k: item[k] for k in ("layout", "zoom", "frame")})
    return dict(fps=fps, size=[video["width"], height], base=base, overlays=overlays, audio=audio,
                joined=parts is not None, key=key, file=str(path), text=text, duration=dur, cc=item["cc"])


def prepare_base(cfg, data, images, audio):
    """Keep effects with no editable equivalent in the vertical backing video."""
    from tempfile import TemporaryDirectory

    path = Path(data["file"])
    with editor.snapshot(cfg, path, data["text"]) as (temp, _):
        item = meme.parse(temp, cfg)
    baked = ["layout"]
    for field in ("ramps", "effects", "reactions", "subwords"):
        if item.get(field):
            baked.append(field)
    if item["speed"] != 1:
        baked.append("speed")
    if item["zoom"] != 1:
        baked.append("zoom")
    if item["mic"] != "off":
        baked.append("mic")
    if item["audio"] in ("music", "both") and not item["sound"]:
        baked.append("music")
    item["cc"] = ""
    if images:
        item.update(caption="", beats=[], edits=[], external_dialogue=True)
    if audio:
        item.update(sfx=[], voices="off")
        if item["sound"] and not item["drop"]:
            item.update(sound=None, drop=None)
            if item["audio"] == "music":
                item["audio"] = "silent"
            else:
                item["audio"] = "game"
    if images and audio:
        item["dialogue"] = []
    folder = cfg["work_dir"] / "editor-export" / path.stem / "layers"
    video = folder / f"{path.stem}-{data['key']}-{int(images)}{int(audio)}-base.mp4"
    if not video.exists():
        with TemporaryDirectory(dir=folder) as scratch:
            cfg = dict(cfg, joined_editor_audio=data["joined"], video=dict(cfg["video"], fps=data["fps"]))
            _, out, _ = meme.render_parsed(cfg, path, scratch, item)
            out.replace(video)
    return video, baked, bool(item["drop"])


def send_layers(cfg, plan, name, client=None, export=False):
    from storypipe import palmier, palmier_tools

    p = client or palmier.Palmier()
    tools = palmier_tools.discover(p)
    return _send(cfg, plan, name, p, tools, export, set())


def _send(cfg, plan, name, p, tools, export, disabled):
    from storypipe import palmier, palmier_tools

    def props(tool):
        return palmier_tools.properties(tools, tool)


    entry = props("add_clips").get("entries", {}).get("items", {}).get("properties", {})
    # Palmier can't name tracks. add_clips without trackIndex makes a new track per call, so Storydesk keeps the ids
    # it created in owned.json and a rebuild removes only those. Tracks the user adds by hand survive.
    tagged = bool("tracks" not in disabled and "trackIndex" in entry and "remove" in props("manage_tracks"))
    owned_file = cfg["work_dir"] / "editor-export" / Path(plan["file"]).stem / "owned.json"
    palmier.open_project(p, "Storydesk 9x16", "9:16")
    fps = plan["fps"]
    layers = []
    baked = set()

    def imports(items, key):
        refs = {}
        for layer in items:
            for part in layer.get("frames", [layer]):
                file = part[key]
                if file not in refs:
                    source = file
                    if key == "path" and "gain" not in entry and layer["gain"] != 1:
                        folder = cfg["work_dir"] / "editor-export" / Path(plan["file"]).stem / "layers"
                        source = str(folder / f"{plan['key']}-audio-{len(refs)}.wav")
                        subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", file,
                                        "-af", f"volume={layer['gain']}", source], check=True)
                    refs[file] = p.call("import_media", source={"path": source})["mediaRef"]
        return refs

    def try_import(items, key, supported):
        if not items or not supported:
            return {}
        try:
            return imports(items, key)
        except (SystemExit, KeyError):
            return {}

    images = try_import(plan["overlays"], "png", tagged and "images" not in disabled)
    sounds = try_import(plan["audio"], "path", tagged and "audio" not in disabled)
    video, effects, drop = prepare_base(cfg, plan, bool(images), bool(sounds))
    baked.update(effects)
    base = palmier.media_ref(p, video)
    layers.append(("sd:base", "video", [dict(mediaRef=base, startFrame=0, source=[0, plan["duration"]])]))
    for layer in plan["overlays"] + plan["audio"]:
        visual = "png" in layer
        refs = images if visual else sounds
        if not refs or (layer["track"] == "sd:sound" and drop):
            baked.add(layer["track"][3:])
            continue
        entries = []
        for frame in layer.get("frames", [layer]):
            length = frame["end"] - frame["start"]
            if length <= 0:
                continue
            start = frame.get("offset", 0)
            clip = dict(mediaRef=refs[frame["png" if visual else "path"]], startFrame=frame["start"],
                        source=[start / fps, (start + length) / fps])
            if not visual and "gain" in entry:
                clip["gain"] = layer["gain"]
            entries.append(clip)
        if entries:
            layers.append((layer["track"], "video" if visual else "audio", entries))

    # Without track ownership, reuse only an identical render. Never clear an unlabelled track.
    if not tagged:
        name += "-" + plan["key"]
    old = next((t for t in p.call("get_media").get("timelines", []) if t["name"] == name), None)
    if old:
        timeline = old["timelineId"]
        p.call("set_active_timeline", timelineId=timeline)
    else:
        options = {"aspectRatio": "9:16"} if "aspectRatio" in props("create_timeline") else {}
        timeline = p.call("create_timeline", name=name, **options)["timelineId"]
    def track_ids():
        return [t["trackId"] for t in p.call("get_timeline").get("tracks", [])]

    if not old or tagged:
        try:
            owned = json.loads(owned_file.read_text()).get(timeline, [])
        except (OSError, ValueError):
            owned = []
        previous = [t for t in track_ids() if t in owned] if old else []
        added = []
        for track, kind, entries in layers:
            before = set(track_ids()) if tagged else set()
            try:
                clips = p.call("add_clips", entries=entries)["clips"]
            except SystemExit:
                if not tagged:
                    raise
                # Some versions import an asset but reject placing it on the timeline.
                # Roll back only this attempt. The prior edit stays intact until success.
                added += [t for t in track_ids() if t not in before]
                if added:
                    p.call("manage_tracks", remove=[{"trackId": t} for t in added])
                missing = "tracks" if track == "sd:base" else "audio" if kind == "audio" else "images"
                return _send(cfg, plan, name, p, tools, export, disabled | {missing})
            if tagged:
                added += [t for t in track_ids() if t not in before]
            if track == "sd:base" and plan["cc"]:
                p.call("apply_color", clipIds=[clips[0]["id"]], reset=True, **palmier.LOOKS[plan["cc"]])
        if previous:
            p.call("manage_tracks", remove=[{"trackId": t} for t in previous])
        if tagged:
            try:
                record = json.loads(owned_file.read_text())
            except (OSError, ValueError):
                record = {}
            record[timeline] = added
            owned_file.parent.mkdir(parents=True, exist_ok=True)
            owned_file.write_text(json.dumps(record))
    if export:
        dest = cfg["cuts_dir"] / "palmier" / f"{name}.mp4"
        dest.parent.mkdir(parents=True, exist_ok=True)
        job = p.call("export_project", timelineId=timeline, outputPath=str(dest), codec="H.264",
                     resolution="Match Timeline")["jobId"]
        palmier.wait_export(p, job)
    return dict(timeline=timeline, layers=len(layers), fallbacks=sorted(baked))
