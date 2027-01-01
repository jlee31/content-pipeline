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
    monkeypatch.setattr(db, "check_files", lambda *_: pytest.fail("unexpected database reconciliation"))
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


def test_plan(scene):
    from storypipe.palmier_layers import plan
    cfg, path = scene
    cue = path.with_suffix(".wav")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.2", str(cue)], check=True)
    text = path.read_text() + f"0.1-0.3 | GO\n0.3-0.9 | edit:OH NO\n0.5 | sfx:{cue}\n"
    result = plan(cfg, path, text)
    assert [(x["track"], x["start"], x["end"]) for x in result["overlays"]] == [
        ("sd:caption", 0, 60), ("sd:beat", 6, 18), ("sd:edit", 18, 54)]
    assert len(result["overlays"][-1]["frames"]) == 2
    assert all(Path(x["png"]).is_file() for x in result["overlays"])
    assert [(x["track"], x["start"]) for x in result["audio"]] == [("sd:sfx", 30)]


@pytest.mark.parametrize("images", [True, False])
def test_rebuild(scene, images):
    from fake_editor import FakePalmier
    from storypipe.palmier_layers import plan, send_layers
    cfg, path = scene
    fake = FakePalmier(images)
    cue = path.with_suffix(".wav")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=d=0.2", str(cue)], check=True)
    data = plan(cfg, path, path.read_text().replace("---", "cc: warm\n---") + f"0.5 | sfx:{cue}\n")
    for _ in range(2):
        result = send_layers(cfg, data, "sample-edit", fake)
        assert result["timeline"] == "existing"
        assert ("caption" in result["fallbacks"]) == (not images)
        # The hand-made and unrecorded tracks stay; the previous run's own tracks are replaced, not stacked.
        assert [t["media"] for t in fake.tracks[2:]] == [["media-mp4"]] + ([["media-png"]] if images else []) + [["media-wav"]]
        assert [t["trackId"] for t in fake.tracks[:2]] == ["keep", "old"]
    assert dict(fake.calls)["apply_color"]["temperature"] == 7300
    assert dict(fake.calls)["add_clips"]["entries"][0]["startFrame"] == 30
    assert "export_project" not in dict(fake.calls)


def test_private_compilation(scene):
    from storypipe import editor, projects
    cfg, path = scene
    cfg.update(memes_dir=path.parent, projects_dir=path.parent / "projects")
    second = path.with_name("second.md")
    second.write_text(path.read_text())
    joined = path.with_name("both.md")
    joined.write_text("parts: sample, second\n---\n")
    with editor.snapshot(cfg, joined) as (temp, _):
        assert temp not in projects.meme_files(cfg)
    result = editor.export(cfg, joined)
    assert result["duration"] == pytest.approx(2, abs=.12)
    assert joined.read_text() == "parts: sample, second\n---\n"
    assert not cfg["review_dir"].exists()


def test_image_placement_fallback(scene):
    from fake_editor import FakePalmier
    from storypipe.palmier_layers import plan, send_layers

    class NoImages(FakePalmier):
        def call(self, tool, **args):
            if tool == "add_clips" and args["entries"][0]["mediaRef"] == "media-png":
                raise SystemExit("still placement unsupported")
            return super().call(tool, **args)

    cfg, path = scene
    client = NoImages()
    result = send_layers(cfg, plan(cfg, path), "sample-edit", client)
    assert "caption" in result["fallbacks"]
    assert [t.get("media") for t in client.tracks] == [None, None, ["media-mp4"]]
