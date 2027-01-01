import json
import subprocess
from pathlib import Path

import pytest

from storypipe import cli, config, db, meme


@pytest.fixture
def scene(tmp_path, monkeypatch):
    cfg = config.load()
    cfg.update(work_dir=tmp_path / "work", review_dir=tmp_path / "review", posted_file=tmp_path / "posted.txt")
    cfg["video"].update(width=360, height=640, fps=30)
    cfg["memes"]["encoder"] = "software"
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(db, "upsert_item", lambda *a, **kw: pytest.fail("unexpected status change"))
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=blue:s=640x360:d=2",
                    str(tmp_path / "source.mp4")], check=True)
    path = tmp_path / "sample.md"
    path.write_text("clip: source.mp4\nstart: 0\nend: 1\ncaption: Hello\n---\n")
    return cfg, path


def test_export(scene, capsys):
    cfg, path = scene
    draft = path.with_suffix(".txt")
    draft.write_text(path.read_text().replace("Hello", "New"))

    def render():
        cli.main(["editor-export", str(path), "--draft-file", str(draft)])
        result = json.loads(capsys.readouterr().out)
        assert result["meme"] == "sample"
        return Path(result["video"])

    video = render()
    assert meme.probe_duration(video) == pytest.approx(1, abs=.08)
    stamp = video.stat().st_mtime_ns
    assert render() == video and video.stat().st_mtime_ns == stamp
    draft.write_text(path.read_text())
    assert render() != video
    assert not cfg["review_dir"].exists() and not cfg["posted_file"].exists()
    assert not list(path.parent.glob(".*.editor-*.md"))
