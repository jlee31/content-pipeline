import shutil
import subprocess

import pytest
from PIL import Image, ImageDraw

from storypipe import meme


def write(path, body):
    path.write_text(body)
    return path


def test_parse_reads_and_validates_cc(tmp_path):
    good = write(tmp_path / "good.md", "clip: x\nstart: 0\nend: 5\ncc: punchy\n---\n")
    assert meme.parse(good)["cc"] == "punchy"

    none = write(tmp_path / "none.md", "clip: x\nstart: 0\nend: 5\n---\n")
    assert meme.parse(none)["cc"] == ""

    bad = write(tmp_path / "bad.md", "clip: x\nstart: 0\nend: 5\ncc: not-a-preset\n---\n")
    with pytest.raises(SystemExit, match="unknown cc preset"):
        meme.parse(bad)

    scored = write(tmp_path / "scored.md", "clip: x\nstart: 0\nend: 5\nscore: 0\n---\n")
    assert meme.parse(scored)["score"] == 0
    with pytest.raises(SystemExit, match="score must be"):
        meme.parse(write(tmp_path / "bad-score.md", "clip: x\nstart: 0\nend: 5\nscore: 101\n---\n"))


def test_parse_keeps_format_label_and_defaults_blank(tmp_path):
    labeled = write(tmp_path / "labeled.md", "clip: x\nstart: 0\nend: 5\nformat: event-hook\n---\n")
    assert meme.parse(labeled)["format"] == "event-hook"

    missing = write(tmp_path / "missing.md", "clip: x\nstart: 0\nend: 5\n---\n")
    assert meme.parse(missing)["format"] == ""

    blank = write(tmp_path / "blank.md", "clip: x\nstart: 0\nend: 5\nformat:\n---\n")
    assert meme.parse(blank)["format"] == ""


@pytest.mark.parametrize("preset", sorted(meme.CC_PRESETS))
def test_build_cmd_bakes_in_the_preset_filter(tmp_path, preset):
    m = {
        "clip": tmp_path / "clip.mp4", "start": 0, "end": 5, "caption": "", "layout": "fit", "zoom": 1,
        "speed": 1, "audio": "game", "title": "", "cc": preset, "beats": [], "sfx": [], "duration": 5,
    }
    cfg = {"video": {"width": 1080, "height": 1920, "fps": 30, "crf": 23},
           "memes": {"font": "x", "size": 64, "beat_font": "x", "beat_size": 120, "loudness": -14}}
    cmd = meme.build_cmd(cfg, m, tmp_path, tmp_path / "out.mp4")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert meme.CC_PRESETS[preset] in graph


def test_build_cmd_omits_filter_when_no_cc(tmp_path):
    m = {
        "clip": tmp_path / "clip.mp4", "start": 0, "end": 5, "caption": "", "layout": "fit", "zoom": 1,
        "speed": 1, "audio": "game", "title": "", "cc": "", "beats": [], "sfx": [], "duration": 5,
    }
    cfg = {"video": {"width": 1080, "height": 1920, "fps": 30, "crf": 23},
           "memes": {"font": "x", "size": 64, "beat_font": "x", "beat_size": 120, "loudness": -14}}
    cmd = meme.build_cmd(cfg, m, tmp_path, tmp_path / "out.mp4")
    graph = cmd[cmd.index("-filter_complex") + 1]
    for filt in meme.CC_PRESETS.values():
        assert filt not in graph


@pytest.mark.parametrize("layout", ["fit", "crop", "half"])
def test_crisp_sharpens_after_the_final_scale(tmp_path, layout):
    from PIL import Image
    img = tmp_path / "r.png"
    Image.new("RGB", (8, 8)).save(img)
    m = {
        "clip": tmp_path / "clip.mp4", "start": 0, "end": 5, "caption": "", "layout": layout, "zoom": 1,
        "speed": 1, "audio": "game", "title": "", "cc": "crisp", "beats": [], "sfx": [], "duration": 5,
        "image": img,
    }
    cfg = {"video": {"width": 1080, "height": 1920, "fps": 30, "crf": 23},
           "memes": {"font": "x", "size": 64, "beat_font": "x", "beat_size": 120, "loudness": -14}}
    cmd = meme.build_cmd(cfg, m, tmp_path, tmp_path / "out.mp4")
    graph = cmd[cmd.index("-filter_complex") + 1]
    crisp = meme.CC_PRESETS["crisp"]
    assert graph.count(crisp) == 1
    # the sharpen chain follows the scale/crop to output size, never precedes it
    chain = next(c for c in graph.split(";") if crisp in c)
    assert chain.index(crisp) > chain.rindex("scale=")


def _mean(im, box):
    data = list(im.crop(box).getdata())
    n = len(data)
    return tuple(sum(p[i] for p in data) / n for i in range(3))


def _sharp(im):
    band = im.crop((520, 160, 760, 240))
    px = band.load()
    w, h = band.size
    acc = cnt = 0
    for y in range(0, h, 2):
        for x in range(1, w):
            acc += abs(px[x, y][0] - px[x - 1, y][0])
            cnt += 1
    return acc / cnt


def test_ultra_matches_the_capcut_pass(tmp_path):
    """Issue 10: ultra is sharper, higher contrast, deeper black, hotter red, bluer highlights."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg not installed")
    chart = Image.new("RGB", (800, 400), (128, 128, 128))
    draw = ImageDraw.Draw(chart)
    for x in range(400):
        v = int(x * 255 / 399)
        draw.line([(x, 0), (x, 120)], fill=(v, v, v))
    draw.rectangle([20, 140, 220, 260], fill=(160, 50, 45))
    draw.rectangle([240, 140, 460, 260], fill=(210, 208, 200))
    for x in range(500, 780, 4):
        c = (100, 100, 100) if ((x - 500) // 4) % 2 == 0 else (150, 150, 150)
        draw.rectangle([x, 140, x + 2, 260], fill=c)
    draw.rectangle([20, 280, 220, 380], fill=(16, 16, 16))
    src_path = tmp_path / "chart.png"
    chart.save(src_path)
    out_path = tmp_path / "graded.png"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(src_path),
         "-filter_complex", f"[0:v]{meme.CC_PRESETS['ultra']}[v]", "-map", "[v]", str(out_path)],
        check=True,
    )
    src, out = Image.open(src_path).convert("RGB"), Image.open(out_path).convert("RGB")
    src_black, out_black = _mean(src, (40, 300, 180, 360)), _mean(out, (40, 300, 180, 360))
    src_red, out_red = _mean(src, (50, 170, 180, 230)), _mean(out, (50, 170, 180, 230))
    src_hi, out_hi = _mean(src, (280, 170, 420, 230)), _mean(out, (280, 170, 420, 230))
    assert sum(out_black) / 3 < sum(src_black) / 3 - 8
    assert out_red[0] - max(out_red[1], out_red[2]) > src_red[0] - max(src_red[1], src_red[2]) + 40
    assert out_hi[2] - out_hi[0] > src_hi[2] - src_hi[0] + 20
    assert _sharp(out) > _sharp(src) * 3
    assert abs(out.getpixel((600, 320))[0] - src.getpixel((600, 320))[0]) < 30


def _first_ink(path):
    image = Image.open(path)
    pixels = image.load()
    width, height = image.size
    for y in range(height):
        for x in range(0, width, 4):
            if pixels[x, y][3] > 20:
                return y
    return height


def test_caption_styles_share_the_lower_overlay(tmp_path):
    from storypipe.config import load
    cfg = load()
    tops = {}
    for style in ("auto", "white", "badge"):
        out = tmp_path / f"{style}.png"
        meme.caption_png(cfg, {
            "caption": "the car is already off its wheels",
            "caption_style": style,
            "layout": "fit",
        }, 0, out)
        tops[style] = _first_ink(out)
    height = cfg["video"]["height"]
    assert tops["auto"] >= int(height * 0.20)
    assert abs(tops["auto"] - tops["white"]) < 40
    assert abs(tops["badge"] - tops["white"]) < 40


@pytest.mark.parametrize("style,darkest", [("auto", 60), ("white", 150)])
def test_white_captions_stay_readable_on_a_white_sky(tmp_path, style, darkest):
    """Seen at phone width (360 px), each letter has to keep a dark edge even when the footage is pure white."""
    from storypipe.config import load
    cfg = load()
    out = tmp_path / "c.png"
    meme.caption_png(cfg, {"caption": "HHHHHHHH", "caption_style": style, "layout": "fit"}, 0, out)
    cap = Image.open(out)
    sky = Image.new("RGBA", cap.size, "white")
    sky.alpha_composite(cap)
    phone = sky.convert("L").resize((360, 640), Image.Resampling.BOX)
    # The first letter's stem, a third of the way down the line and clear of its crossbar.
    left, top, _, bottom = cap.convert("RGBa").getchannel("R").point(lambda a: 255 * (a > 200)).getbbox()
    y = (top + (bottom - top) // 3) // 3
    assert max(phone.getpixel((left // 3 - n, y)) for n in (1, 2)) <= darkest
    assert phone.getpixel((left // 3 + 2, y)) >= 230   # and the letter itself is still white


def test_tweet_card_sits_at_the_top(tmp_path):
    from storypipe.config import load
    cfg = load()
    out = tmp_path / "tweet.png"
    meme.caption_png(cfg, {
        "caption": "when you miss the turn",
        "caption_style": "tweet",
        "layout": "fit",
    }, 0, out)
    image = Image.open(out)
    width, height = image.size
    top = _first_ink(out)
    assert top < int(height * 0.12)
    pixels = image.load()
    white = 0
    for x in range(width):
        red, green, blue, alpha = pixels[x, top + 36]
        if alpha > 200 and red > 240 and green > 240 and blue > 240:
            white += 1
    assert white > width * 0.7


def test_reaction_fills_the_frame_and_sfx_ducks_the_gameplay(tmp_path):
    gif = tmp_path / "wow.gif"
    Image.new("P", (8, 8)).save(gif)
    boom = tmp_path / "boom.mp3"
    boom.write_bytes(b"not-audio")
    m = {
        "clip": tmp_path / "clip.mp4", "start": 0, "end": 8, "caption": "", "layout": "fit", "zoom": 1,
        "speed": 1, "audio": "game", "title": "", "cc": "", "beats": [],
        "sfx": [(1.2, boom)], "reactions": [(1.0, 3.0, gif)], "duration": 8,
    }
    cfg = {"video": {"width": 1080, "height": 1920, "fps": 30, "crf": 23},
           "memes": {"font": "x", "size": 64, "beat_font": "x", "beat_size": 120, "loudness": -14}}
    cmd = meme.build_cmd(cfg, m, tmp_path, tmp_path / "out.mp4")
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "zoompan" not in graph
    assert f"-i {gif}" in " ".join(cmd) or str(gif) in cmd
    assert "[reaction1]overlay=0:0" in graph
    assert "sidechaincompress" in graph and "afade=t=in:d=0.012" in graph
    assert "dropout_transition=0" in graph


def test_caption_seconds(tmp_path):
    header = "clip: x\nstart: 10\nend: 30\nspeed: 2\n"
    path = tmp_path / "clip.md"
    cfg = {"video": {"width": 360, "height": 640, "fps": 30, "crf": 23},
           "memes": {"loudness": -14}}
    for value, expected in [("5", ":enable='lt(t,5.0)'"), ("", "")]:
        draft = meme.parse(write(path, header + f"caption_seconds: {value}\n---\n"))
        cmd = meme.build_cmd(cfg, draft, tmp_path, tmp_path / "out.mp4")
        assert f"[1:v]overlay=0:0{expected}[v0]" in cmd[cmd.index("-filter_complex") + 1]
    for value in ("0", "-1", "nan", "inf", "bad"):
        with pytest.raises(SystemExit, match="caption_seconds"):
            meme.parse(write(path, header + f"caption_seconds: {value}\n---\n"))
