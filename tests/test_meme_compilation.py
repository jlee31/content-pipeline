import subprocess

import pytest

from storypipe import meme, trending


@pytest.fixture
def folder(tmp_path, clip_config, monkeypatch):
    monkeypatch.setattr(trending, "youtube_trending", lambda cfg, game: [])
    clip_config["work_dir"] = tmp_path / "work"
    clip_config["review_dir"] = tmp_path / "review"
    clip = tmp_path / "rec.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=24",
                    "-f", "lavfi", "-i", "sine=f=220", "-t", "6", "-pix_fmt", "yuv420p", clip], check=True)
    memes = tmp_path / "memes"
    memes.mkdir()
    (memes / "a.md").write_text(f"clip: {clip}\nstart: 0\nend: 2\ncaption: first\n---\n")
    (memes / "b.md").write_text(f"clip: {clip}\nstart: 3\nend: 6\ncaption: second\n---\n")
    return memes


def test_compilation_renders_parts_and_joins_them(folder, clip_config):
    path = folder / "all.md"
    path.write_text("parts: b, a\ntitle: both of them\n")
    assert not meme.is_draft(path)
    duration = meme.run(clip_config, path)
    review = clip_config["review_dir"]
    assert duration == pytest.approx(5, abs=0.2)
    assert meme.media_duration(review / "all.mp4") == pytest.approx(5, abs=0.2)
    assert (review / "a.mp4").is_file() and (review / "b.mp4").is_file()
    assert (review / "all.jpg").is_file()
    assert (review / "all.txt").read_text().startswith("both of them\n")


@pytest.mark.parametrize("parts", ["a", "a, missing", "a, all"])
def test_compilation_rejects_bad_parts(folder, clip_config, parts):
    path = folder / "all.md"
    path.write_text(f"parts: {parts}\n")
    with pytest.raises(SystemExit):
        meme.run(clip_config, path)
