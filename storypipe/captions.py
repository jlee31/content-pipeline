"""Stage 5a: words.json -> captions/*.png + captions/list.txt (ffmpeg concat timeline).

Homebrew's ffmpeg ships without libass, so instead of an .ass file we draw each caption
state (chunk + highlighted word) with Pillow and let ffmpeg overlay the image sequence."""
import shutil

from PIL import Image, ImageDraw, ImageFont

from storypipe.config import read_json

BOX_H = 520        # caption strip height in px
MAX_HOLD = 0.6     # keep a caption up at most this long after its last word ends
SIDE_MARGIN = 60


def chunk_words(words, max_words):
    """Group words into on-screen chunks; never run a chunk across sentence ends or commas."""
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) >= max_words or w["text"][-1:] in ".!?,;:":
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def layout(texts, font_path, size, max_w, stroke):
    """Greedy line wrap. Shrinks the font if a single word is still too wide."""
    while True:
        font = ImageFont.truetype(font_path, size)
        space = font.getlength(" ")
        widths = [font.getlength(t) + stroke * 2 for t in texts]
        if max(widths) <= max_w or size <= 40:
            break
        size -= 6
    lines, line, line_w = [], [], 0
    for i, w in enumerate(widths):
        extra = w if not line else w + space
        if line and line_w + extra > max_w:
            lines.append((line, line_w))
            line, line_w = [], 0
            extra = w
        line.append(i)
        line_w += extra
    lines.append((line, line_w))
    return font, space, lines


def draw_chunk(chunk, active, cfg_c, width):
    texts = [w["text"].upper() if cfg_c["uppercase"] else w["text"] for w in chunk]
    stroke = cfg_c["stroke"]
    font, space, lines = layout(texts, cfg_c["font"], cfg_c["size"], width - 2 * SIDE_MARGIN, stroke)
    ascent, descent = font.getmetrics()
    line_h = ascent + descent + stroke
    img = Image.new("RGBA", (width, BOX_H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    y = (BOX_H - line_h * len(lines)) / 2
    for idxs, line_w in lines:
        x = (width - line_w) / 2 + stroke
        for i in idxs:
            color = cfg_c["highlight"] if i == active else cfg_c["color"]
            draw.text((x, y), texts[i], font=font, fill=color,
                      stroke_width=stroke, stroke_fill=cfg_c["stroke_color"])
            x += font.getlength(texts[i]) + space + stroke * 2
        y += line_h
    return img


def timeline(words, chunks, start_at, duration):
    """Return [(t_start, t_end, chunk_idx, word_idx | None)] covering [0, duration).
    word_idx None means 'show nothing'."""
    events = []
    for ci, chunk in enumerate(chunks):
        next_chunk_start = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else duration
        for wi, w in enumerate(chunk):
            t0 = w["start"]
            if wi + 1 < len(chunk):
                t1 = chunk[wi + 1]["start"]
            else:
                t1 = min(next_chunk_start, w["end"] + MAX_HOLD)
            if t1 > start_at:
                events.append((max(t0, start_at), t1, ci, wi))
    # fill gaps with blanks
    out, t = [], 0.0
    for t0, t1, ci, wi in events:
        if t0 > t + 1e-3:
            out.append((t, t0, None, None))
        out.append((max(t0, t), t1, ci, wi))
        t = t1
    if t < duration:
        out.append((t, duration, None, None))
    return [e for e in out if e[1] - e[0] > 1e-3]


def run(cfg, d):
    data = read_json(d / "words.json")
    cfg_c, width = cfg["captions"], cfg["video"]["width"]
    out = d / "captions"
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()

    # During the title the Reddit card is on screen, so captions start after it.
    body_words = [w for w in data["words"] if w["start"] >= data["title_end"] - 0.05]
    chunks = chunk_words(body_words, cfg_c["max_words"])
    events = timeline(body_words, chunks, data["title_end"], data["duration"])

    Image.new("RGBA", (width, BOX_H), (0, 0, 0, 0)).save(out / "blank.png")
    lines = []
    for n, (t0, t1, ci, wi) in enumerate(events):
        name = "blank.png"
        if ci is not None:
            name = f"c{n:05d}.png"
            draw_chunk(chunks[ci], wi, cfg_c, width).save(out / name)
        lines += [f"file '{name}'", f"duration {t1 - t0:.4f}"]
    lines.append(f"file '{name}'")  # concat demuxer needs the last file repeated
    (out / "list.txt").write_text("\n".join(lines) + "\n")
    print(f"captions: {len(chunks)} chunks, {len(events)} states")
