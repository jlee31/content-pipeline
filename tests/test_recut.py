import subprocess

import pytest

from storypipe import meme, recut


def test_zero_length_words_and_reordered_replay():
    data = [(1, 1, 1.5, "first"), (2, 10, 10, "what"), (2, 10, 10, "the"), (2, 10, 11, "hell!")]
    edits, timeline = recut.plan(["@what the hell", "0-2", "0-2"], data, 15)
    assert recut.engine.total_duration(edits) == 5.8
    assert list(recut.cues(timeline)) == [
        (0.35, 1.35, "what the hell!"), (2.8, 3.3, "first"), (4.8, 5.3, "first")]


def test_ambiguous_and_invalid_edits():
    data = [(1, 1, 2, "go"), (2, 3, 4, "go")]
    for cuts in [["@go"], ["@missing"], ["0-0.1"], ["0-1"] * 13, ["0-190"], ["nan-1"]]:
        with pytest.raises(recut.engine.RecutError):
            recut.plan(cuts, data, 200)
    edits, _ = recut.plan(["0.9-4.1"], data, 5, snap=True)
    assert edits == [{"start": 0.65, "end": 4.45}]


def test_recut_exports_obs_audio_and_subtitles(tmp_path, monkeypatch, clip_config):
    folder = tmp_path / "project's footage/duo"
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text("recording: source.mov\n")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=24",
                    "-f", "lavfi", "-i", "sine=f=440", "-map", "0:v", "-map", "1:a", "-map", "1:a",
                    "-pix_fmt", "yuv420p", "-t", "6", folder / "source.mov"], check=True)
    clip_config.update(root=tmp_path, projects_dir=folder.parent)
    monkeypatch.setattr(recut.config, "load", lambda: clip_config)
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    monkeypatch.setattr(recut.transcript, "words", lambda *_: [(1, 1, 1.5, "go"), (2, 4, 4.5, "stop")])
    args = ["duo", "--cut", "3-5", "--cut", "0-2", "--track", "2", "--name", "mix", "--burn", "--preview"]
    recut.main(args)
    draft = meme.parse(folder / "memes/recut-duo-mix.md", clip_config)
    assert draft["beats"] == [(1, 1.5, "stop"), (3, 3.5, "go")]
    assert meme.audio_track_count(draft["clip"]) == 2
    assert "00:00:03,000 --> 00:00:03,500" in (folder / "cuts/recut-duo-mix.srt").read_text()
    assert abs(meme.probe_duration(folder / "cuts/recut-duo-mix.mp4") - 4) < 0.1
    with pytest.raises(SystemExit, match="Preserved"):
        recut.main(args)
