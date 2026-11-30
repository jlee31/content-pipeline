from pathlib import Path

import pytest
from PIL import Image

from storypipe import meme
from storypipe.config import load

pytestmark = pytest.mark.skipif(not Path(meme.EMOJI_FONT).exists(), reason="needs Apple Color Emoji")


def colored(path):
    """Pixels that are neither black, white nor gray: only a color emoji draws those."""
    return sum(1 for r, g, b, a in Image.open(path).get_flattened_data() if a > 200 and max(r, g, b) - min(r, g, b) > 60)


def test_runs_split_emoji_from_text():
    assert list(meme._runs("ON THIS 😭!")) == [("ON THIS ", False), ("😭", True), ("!", False)]
    assert list(meme._runs("plain")) == [("plain", False)]


@pytest.mark.parametrize("layout,style", [("fit", "auto"), ("crop", "auto"), ("fit", "white"), ("fit", "badge"), ("half", "auto")])
def test_caption_draws_color_emoji(tmp_path, layout, style):
    cfg = load()
    out = tmp_path / "c.png"
    meme.caption_png(cfg, {"caption": "I SPENT 20 MINUTES ON THIS 😭", "caption_style": style, "layout": layout}, 420, out)
    assert colored(out) > 100


def test_beat_draws_color_emoji(tmp_path):
    cfg = load()
    meme.beat_png(cfg, "nah 🔥", 900, tmp_path / "b.png")
    assert colored(tmp_path / "b.png") > 100
