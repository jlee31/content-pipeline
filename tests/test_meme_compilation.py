import re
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


def test_compilation_joins_parts_then_renders_like_a_meme(folder, clip_config, monkeypatch):
    # Keep the joined clip outside ROOT and use a synthetic sound in place of local assets.
    root = folder.parent / "repo"
    effects = root / "assets" / "soundeffects"
    effects.mkdir(parents=True)
    monkeypatch.setattr(meme, "ROOT", root)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=duration=0.25",
                    effects / "tone.wav"], check=True)
    path = folder / "all.md"
    path.write_text("parts: b, a\ntitle: both of them\n")
    assert not meme.is_draft(path)
    meme.run(clip_config, path)
    joined = folder.parent / "cuts" / "all.mp4"
    assert meme.media_duration(joined) == pytest.approx(5, abs=0.2)
    fields = path.read_text()
    assert f"clip: {joined}\nstart: 0\n" in fields
    assert re.search(r"(?m)^end: 5(\.\d+)?$", fields)
    review = clip_config["review_dir"]
    assert (review / "a.mp4").is_file() and (review / "b.mp4").is_file()
    assert (review / "all.txt").read_text().startswith("both of them\n")

    # Trim and a sound effect work the way they do on any meme; the joined file is rebuilt each render.
    # ffprobe length can be 5 or 5.01 depending on the encoder, so rewrite whatever end was written.
    path.write_text(re.sub(r"(?m)^end: 5(\.\d+)?$", "end: 4", fields, count=1) + "---\n1 | sfx: tone.wav\n")
    assert meme.run(clip_config, path) == pytest.approx(4)
    assert meme.media_duration(review / "all.mp4") == pytest.approx(4, abs=0.2)
    assert meme.media_duration(joined) == pytest.approx(5, abs=0.2)


@pytest.mark.parametrize("parts", ["a", "a, missing", "a, all"])
def test_compilation_rejects_bad_parts(folder, clip_config, parts):
    path = folder / "all.md"
    path.write_text(f"parts: {parts}\n")
    with pytest.raises(SystemExit):
        meme.run(clip_config, path)

