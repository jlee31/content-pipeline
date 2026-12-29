import subprocess

import pytest

from storypipe import config, meme, publish, sound


@pytest.fixture(autouse=True)
def tokens_in_work_dir(monkeypatch):
    """Keep tests away from the real login tokens in secrets/: each test's tokens go in its own work dir."""
    monkeypatch.setattr(publish, "token_dir", lambda cfg: cfg["work_dir"])


@pytest.fixture
def fake_download(monkeypatch):
    def download(url, dest_dir):
        path = dest_dir / "src.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=10", path], check=True)
        return path, "Some Phonk Song (Slowed)"

    monkeypatch.setattr(sound, "download", download)


@pytest.fixture
def clip_config(tmp_path):
    cfg = config.load()
    cfg["video"].update(width=360, height=640, fps=24, crf=23)
    cfg["memes"]["encoder"] = "software"
    cfg["sounds"]["dir"] = tmp_path
    return cfg


@pytest.fixture
def draft(tmp_path, clip_config):
    def parse(head="", body="", end=8):
        path = tmp_path / "draft.md"
        path.write_text(f"clip: x\nstart: 0\nend: {end}\n{head}\n---\n{body}")
        return meme.parse(path, clip_config)
    return parse


@pytest.fixture
def render_clip(tmp_path, clip_config):
    def render(parsed):
        parsed["clip"] = tmp_path / "input.mp4"
        subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=24",
                        "-f", "lavfi", "-i", "sine=f=220", "-t", str(parsed["end"]),
                        "-pix_fmt", "yuv420p", parsed["clip"]], check=True)
        out = tmp_path / "result.mp4"
        subprocess.run(meme.build_cmd(clip_config, parsed, tmp_path, out), check=True, timeout=60)
        return meme.media_duration(out)
    return render
