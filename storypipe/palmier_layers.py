"""Plan frame-aligned Storydesk layers independently of a live editor."""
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
                key=key, file=str(path), text=text, duration=dur, cc=item["cc"])
