"""Real frame checks for Studio cues in the standard Storydesk renderer."""
import subprocess

import numpy as np
import pytest

from storypipe import meme


def frame(tmp_path, t):
    rgb = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", str(t), "-i", tmp_path / "result.mp4",
        "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ])
    return np.frombuffer(rgb, np.uint8).reshape(640, 360, 3).astype(float)


def test_effects_control_only_gameplay(tmp_path, draft, render_clip):
    edit = draft(body="0.5-1.5 | fx:bw_moment\n0.6-1.2 | fx:punch_in\n"
                      "1.7-2.1 | fx:zoom_in\n2.2-2.8 | fx:zoom_pulse\n"
                      "1.7-2.2 | fx:color_pop\n0.1-0.4 | fx:flash\n1-2 | fx:vignette", end=3)
    assert len(edit.get("effects", [])) == 7
    assert not edit["beats"]
    assert abs(render_clip(edit) - 3) < 0.08
    assert np.ptp(frame(tmp_path, 1), axis=2).mean() < 3
    assert np.ptp(frame(tmp_path, 2.5), axis=2).mean() > 50


@pytest.mark.parametrize("line", ["1-2 | fx:unknown", "1-2 | fx:zoom_in nan", "1-2 | fx:flash;movie=x",
                                   "1-2 | fx:punch_in\n1.5-2 | fx:zoom_in", "2-1 | sub:bad"])
def test_invalid_cues_are_not_drawn_as_text(draft, line):
    with pytest.raises(SystemExit):
        draft(body=line)


@pytest.mark.parametrize("style", ["plain", "highlight", "pop"])
def test_subtitles_keep_word_timing_and_ignore_directives(style, tmp_path, draft, render_clip):
    item = draft(f"subtitles: {style}", "0.5-1 | sub:Go\n1-1.6 | sub:sfx:wait\n0-2 | fx:bw_moment", end=2)
    assert not item["beats"] and not item["sfx"]
    assert not meme.is_draft(tmp_path / "draft.md")
    assert abs(render_clip(item) - 2) < 0.08
    for t in (0.15, 1.9):
        assert np.ptp(frame(tmp_path, t), axis=2).max() < 12
    during = frame(tmp_path, 0.75)[340:470]
    following = frame(tmp_path, 1.25)[340:470]
    if style != "plain":
        assert (np.ptp(during, axis=2) > 90).sum() > 20
        assert (np.ptp(following, axis=2) > 90).sum() > 20
    else:
        assert (during.min(axis=2) > 240).sum() > 40


def test_full_width_layout_preserves_sides(tmp_path, draft, render_clip):
    item = draft("frame: wide", end=2)
    assert abs(render_clip(item) - 2) < 0.1
    # testsrc's vertical red and cyan bars, both cropped out by a center cover.
    row = frame(tmp_path, .8)[225]
    assert row[60, 0] > 215 and row[60, 1] < 30
    assert row[303, 2] > 215 and row[303, 0] < 30
