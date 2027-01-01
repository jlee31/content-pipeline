import subprocess

import pytest

from storypipe import meme, shorts


def test_best_scan_pick_survives_and_snaps_to_speech():
    moments = [{"peak": 11, "score": 45}, {"peak": 12, "score": 71}, {"peak": 29, "score": 50}]
    data = [(0, 10, 11, "hey"), (1, 17, 18, "stop")]
    picks = shorts.select(data, 30, moments)
    assert [(p["start"], p["end"], p["predicted_score"]) for p in picks] == [
        (9.65, 18.45, 71), (22, 30, 50)]


def test_query_keeps_complete_phrase_and_respects_edges():
    data = [(0, 0, 1, "Wait"), (0, 1, 2, "wait!")]
    picks = shorts.select(data, 4, [], query="wait")
    assert len(picks) == 1
    assert (picks[0]["start"], picks[0]["end"]) == (0, 4)
    assert not shorts.select(data, 4, [], query="missing")
    assert not shorts.select(data, 4, [], at=5)


def test_phrase_to_storydesk_and_mp4(tmp_path, clip_config, monkeypatch):
    folder = tmp_path / "projects/duo"
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text("recording: game.mov\n")
    video = folder / "game.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=320x180:rate=24",
                    "-f", "lavfi", "-i", "sine=f=220", "-t", "10", "-pix_fmt", "yuv420p", video], check=True)
    clip_config.update(root=tmp_path, projects_dir=folder.parent)
    monkeypatch.setattr(shorts.config, "load", lambda: clip_config)
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    monkeypatch.setattr(shorts.transcript, "words", lambda *_: [(1, 4, 5, "Stop!")])
    args = ["duo", "--query", "stop"]
    shorts.main(args)
    assert not (folder / "memes").exists()
    shorts.main(args + ["--preview"])
    draft, = (folder / "memes").glob("*.md")
    output, = (folder / "cuts").glob("*.mp4")
    assert meme.parse(draft, clip_config)["clip"] == video
    assert meme.src_size(output) == (360, 640)
    assert meme.audio_track_count(output) == 1
    assert abs(meme.probe_duration(output) - 8) < 0.1
    draft.write_text("my edits")
    with pytest.raises(SystemExit, match="Preserved"):
        shorts.main(args + ["--save"])
    assert draft.read_text() == "my edits"
