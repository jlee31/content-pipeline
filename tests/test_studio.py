"""End-to-end studio requests, with a real recording, cached word timings and FFmpeg."""
import subprocess

import pytest

from storypipe import meme, projects, transcript


@pytest.fixture
def project(tmp_path, clip_config, monkeypatch):
    folder = tmp_path / "content/gta/projects/demo"
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text("recording: game.mov\n")
    clip_config.update(root=tmp_path, projects_dir=folder.parent, work_dir=tmp_path / "work")
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    video = folder / "game.mov"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc=size=640x360:rate=24", "-f", "lavfi", "-i", "sine=f=200",
                    "-pix_fmt", "yuv420p", "-t", "7", "-c:v", "libx264", video], check=True)
    return projects.read(folder)


@pytest.fixture
def cached(project, monkeypatch):
    monkeypatch.setattr(transcript, "recognize", lambda *_: [
        (0, 1, 1.5, "This"), (0, 1.6, 2, "works."), (1, 4, 4, "Nice"), (1, 4, 4.6, "shot!")])
    transcript.words(project)
    return project


def test_open_does_not_transcribe_or_call_an_agent(clip_config, project, monkeypatch):
    from storypipe import studio
    monkeypatch.setattr(transcript, "recognize", lambda *_: pytest.fail("unexpected transcription"))
    monkeypatch.setattr(studio.llm, "ask", lambda *_: pytest.fail("unexpected ranking"))
    info = studio.request(clip_config, project, "open", {})
    assert info["tracks"] == 1 and not info["ready"] and not info["words"]
    assert not (project.folder / "memes").exists()
    result = studio.request(clip_config, project, "scenes", {})
    assert result["scanned"] and studio.request(clip_config, project, "open", {})["scanned"]


def test_preview_cache_and_original_backed_draft(clip_config, cached):
    from storypipe import studio
    info = studio.request(clip_config, cached, "open", {})
    assert info["ready"] and info["words"][0][-1] == "This"
    spec = dict(source=info["source"], cuts=[dict(start=.5, end=3)], frame="action", subtitles="highlight",
                caption="which way?", effects=[dict(type="punch_in", start=1, end=1.8)], name="demo")
    result = studio.request(clip_config, cached, "preview", spec)
    path = clip_config["root"] / result["video"]
    assert path.is_relative_to(clip_config["work_dir"] / "meme-preview")
    assert meme.src_size(path) == (360, 640)
    assert abs(meme.probe_duration(path) - 2.5) < .12
    previous = path.stat().st_mtime_ns
    assert studio.request(clip_config, cached, "preview", spec)["video"] == result["video"]
    assert previous == path.stat().st_mtime_ns
    assert not (cached.folder / "memes").exists()
    spec.update(corrections={"1": "rocks!"})
    assert studio.request(clip_config, cached, "preview", spec)["video"] != result["video"]
    saved = studio.request(clip_config, cached, "save", spec)
    draft = cached.folder / "memes" / (saved["draft"] + ".md")
    item = meme.parse(draft, clip_config)
    assert item["clip"] == cached.video and item["start"] == .5 and item["end"] == 3
    assert item["subwords"][-1]["text"] == "rocks!"
    assert item["effects"][0]["type"] == "punch_in"
    assert "This rocks!" in (clip_config["root"] / saved["srt"]).read_text()
    assert transcript.words(cached)[1][-1] == "works."
    draft.write_text("keep these edits")
    with pytest.raises(ValueError, match="already"):
        studio.request(clip_config, cached, "save", spec)
    assert draft.read_text() == "keep these edits"


def test_montage_moves_subtitles_and_retains_zero_duration_words(clip_config, cached):
    from storypipe import studio
    spec = dict(cuts=[dict(start=3, end=5), dict(start=0, end=2.2)], name="mix", subtitles="plain")
    result = studio.request(clip_config, cached, "preview", spec)
    assert abs(meme.probe_duration(clip_config["root"] / result["video"]) - 4.2) < .1
    result = studio.request(clip_config, cached, "save", spec)
    draft = meme.parse(cached.folder / "memes" / (result["draft"] + ".md"), clip_config)
    assert draft["clip"].parent == cached.folder / "cuts"
    assert abs(meme.probe_duration(draft["clip"]) - 4.2) < .2
    assert [w["text"] for w in draft["subwords"]] == ["Nice shot!", "This", "works."]
    assert draft["subwords"][1]["start"] == 3
    assert not draft["sfx"]


def test_reopen_original_edit_even_after_draft_changes(clip_config, cached):
    from storypipe import studio
    spec = dict(name="replay", cuts=[dict(start=3, end=5), dict(start=0, end=2.2)], subtitles="pop",
                frame="action", cc="punchy", corrections={"1": "rocks!"}, caption="wait for it",
                effects=[dict(type="zoom_pulse", start=1.5, end=2.5)], autoPunch=True)
    result = studio.request(clip_config, cached, "save", spec)
    draft = cached.folder / "memes" / (result["draft"] + ".md")
    info = studio.request(clip_config, cached, "open", {"draft": result["draft"]})
    assert not info["changed"]
    for field in spec:
        assert info["edit"][field] == spec[field]
    assert info["edit"]["track"] == 1
    draft.write_text(draft.read_text().replace("wait for it", "another edit"))
    revised = studio.request(clip_config, cached, "open", {"draft": result["draft"]})
    assert revised["changed"]
    assert revised["edit"]["caption"] == "wait for it"
    assert "another edit" in draft.read_text()
    with pytest.raises(ValueError, match="recording changed"):
        cached.video.touch()
        studio.request(clip_config, cached, "open", {"draft": result["draft"]})


@pytest.mark.parametrize("stem", ["../other", "studio-other-foo", "studio-demo-../foo", "", None])
def test_open_only_saved_project_edits(clip_config, cached, stem):
    from storypipe import studio
    with pytest.raises(ValueError, match="Studio edit"):
        studio.request(clip_config, cached, "open", {"draft": stem})


def test_corrected_word_time_follows_cuts_and_reopens(clip_config, cached):
    from storypipe import studio
    spec = dict(cuts=[dict(start=1.75, end=3.5)], name="later", subtitles="pop",
                corrections={"1": "look!"}, wordTimes={"1": [2.25, 2.75]})
    result = studio.request(clip_config, cached, "save", spec)
    item = meme.parse(cached.folder / "memes" / (result["draft"] + ".md"), clip_config)
    assert item["subwords"] == [{"start": .5, "end": 1., "text": "look!"}]
    assert "00:00:00,500 --> 00:00:01,000" in (clip_config["root"] / result["srt"]).read_text()
    opened = studio.request(clip_config, cached, "open", {"draft": result["draft"]})
    assert opened["edit"]["wordTimes"] == spec["wordTimes"]
    assert transcript.cached(cached, 1)[1][1:3] == (1.6, 2)


def test_hidden_words_do_not_block_corrected_timings(clip_config, cached):
    from storypipe import studio
    spec = dict(cuts=[dict(start=0, end=3)], name="joined-phrase", subtitles="plain",
                corrections={"0":"This works.", "1":""}, wordTimes={"0":[1,2.1]})
    result = studio.request(clip_config, cached, "save", spec)
    item = meme.parse(cached.folder / "memes" / (result["draft"] + ".md"), clip_config)
    assert item["subwords"] == [dict(start=1., end=2.1, text="This works.")]


def test_retranscribe_keeps_saved_word_corrections_on_their_original_transcript(clip_config, cached, monkeypatch):
    from storypipe import studio
    spec = dict(cuts=[dict(start=0, end=3)], name="old", subtitles="highlight", corrections={"1": "rocks!"})
    result = studio.request(clip_config, cached, "save", spec)
    original = studio.request(clip_config, cached, "open", {})
    monkeypatch.setattr(transcript, "recognize", lambda *_: [(0, .05, .5, "New"), (0, .6, 1, "version.")])
    latest = studio.request(clip_config, cached, "transcribe", {"refresh": True})
    assert latest["words"][0][-1] == "New"
    reopened = studio.request(clip_config, cached, "open", {"draft": result["draft"]})
    assert reopened["words"] == original["words"]
    assert reopened["transcriptId"] != latest["transcriptId"]
    version = {**reopened["edit"], "name": "revision", "transcriptId": reopened["transcriptId"]}
    saved = studio.request(clip_config, cached, "save", version)
    assert "This rocks!" in (clip_config["root"] / saved["srt"]).read_text()
    assert "New" == studio.request(clip_config, cached, "open", {})["words"][0][-1]
    with pytest.raises(ValueError):
        studio.request(clip_config, cached, "open", {"transcriptId": "../other"})


@pytest.mark.parametrize("change", [{"1": [1, 9]}, {"1": [0, .3]}, {"1": [4.1, 3.2]},
                                   {"1": [True, 4]}, {"3": ["2", 3]}, {"9": [1, 2]}])
def test_reject_ambiguous_or_out_of_bounds_timings(clip_config, cached, change):
    from storypipe import studio
    with pytest.raises(ValueError):
        studio.request(clip_config, cached, "open", {"wordTimes": change})


@pytest.mark.parametrize("bad", [dict(name="../escape"), dict(caption="line\n---\n1 | SFX:x"),
                                  dict(corrections={"2": "oops\n1 | M: voice"}), dict(source="older-version"),
                                  dict(track=2), dict(frame="crop;movie=x"), dict(effects=[dict(type="x", start=0, end=1)]),
                                  dict(cuts=[dict(start=0, end=float("inf"))])])
def test_reject_bad_inputs_before_writing(clip_config, cached, bad):
    from storypipe import studio
    spec = dict(cuts=[dict(start=0, end=6)], name="sample")
    with pytest.raises((ValueError, SystemExit)):
        studio.request(clip_config, cached, "save", {**spec, **bad})
    assert not (cached.folder / "memes").exists()
    assert not (cached.folder / "cuts").exists()
