import numpy as np
from PIL import Image

from storypipe import config, meme


def test_parse_edit_lines_uppercase_strip_emoji_and_default_ends(draft):
    m = draft(body="\n1 | edit:yes sir, i 😭\n2.2 | edit:struck my son.\n")
    assert m["edits"] == [(1.0, 2.2, "YES SIR, I"), (2.2, 4.7, "STRUCK MY SON.")]


def test_edit_frames_reveal_words_and_ghost_previous_line():
    f = meme.edit_frames([(0.0, 2.0, "YES SIR, I"), (2.0, 4.0, "STRUCK MY SON.")])
    assert [x[2] for x in f[:3]] == [1, 2, 3]
    assert f[0][:2] == (0.0, 0.3) and f[2][1] == 2.0
    assert f[3][4] == "YES SIR, I" and f[0][4] is None


def test_no_ghost_after_a_gap():
    f = meme.edit_frames([(0.0, 1.0, "A"), (2.0, 3.0, "B")])
    assert f[-1][4] is None


def pixels(tmp_path, text, shown, ghost=None):
    path = tmp_path / "edit.png"
    meme.edit_png(config.load(), text, shown, ghost, path)
    return np.array(Image.open(path))


def test_edit_png_glows_green_and_ghosts_purple(tmp_path):
    red, green, blue, alpha = pixels(tmp_path, "YES SIR, I", 3, "STRUCK MY SON.").T
    assert ((green > red) & (alpha > 20) & (alpha < 200)).sum() > 1000
    assert ((blue > green) & (alpha > 30)).sum() > 1000


def test_reveal_keeps_word_positions(tmp_path):
    def left(shown):
        return np.where(pixels(tmp_path, "YES SIR, I", shown)[:, :, 3] > 220)[1].min()
    assert left(1) == left(3)


def test_long_edit_line_fits_width(tmp_path):
    image = pixels(tmp_path, "I THOUGHT I COULD MAKE THAT TURN BUT I WAS SO WRONG", 12)
    y, x = np.where(image[:, :, 3] > 220)
    assert x.min() >= meme.PAD and x.max() < image.shape[1] - meme.PAD
    assert y.max() - y.min() > 75


def test_build_cmd_overlays_each_edit_frame(tmp_path, draft, clip_config):
    parsed = draft(body="0 | edit:YES SIR, I")
    cmd = meme.build_cmd(clip_config, parsed, tmp_path, "out")
    assert cmd.count("-loop") == 4
    assert "enable='between(t,0.000,0.300)'" in cmd[cmd.index("-filter_complex") + 1]


def test_edit_render_runs_in_ffmpeg(draft, render_clip):
    parsed = draft(body="0-2 | edit:YES SIR, I\n2 | edit:STRUCK MY SON.", end=4)
    assert parsed["edits"][-1][1] == 4
    assert abs(render_clip(parsed) - 4) < 0.1


def test_edits_with_effects_without_game_audio(draft, tmp_path, clip_config, monkeypatch):
    monkeypatch.setattr(meme, "media_duration", lambda _: 0.5)
    parsed = draft(body="0 | edit:LOOK")
    parsed["sfx"] = [(0, tmp_path / "hit.wav")]
    cmd = meme.build_cmd(clip_config, parsed, tmp_path, "out", game_audio=False)
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "[sfxsc]anullsink" in graph


def test_edit_only_meme_is_ready_for_batch(tmp_path):
    path = tmp_path / "edit.md"
    path.write_text("clip: x\nstart: 0\nend: 5\n---\n0 | edit:GO")
    assert not meme.is_draft(path)
