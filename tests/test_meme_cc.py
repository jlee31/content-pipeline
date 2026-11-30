import pytest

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
