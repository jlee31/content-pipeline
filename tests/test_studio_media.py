"""Decode rendered frames and audio, including a maximum-length sequence of cuts."""
import json
import subprocess

import numpy as np
import pytest

from storypipe import meme, projects, studio


@pytest.fixture
def recording(tmp_path, clip_config, monkeypatch):
    root = tmp_path / "clip studio's [trial]"
    folder = root / "content/gta/projects/demo"
    folder.mkdir(parents=True)
    (folder / "project.yaml").write_text("recording: game.mov\n")
    clip_config.update(root=root, projects_dir=folder.parent, work_dir=root / "work", review_dir=root / "review")
    monkeypatch.setattr(meme, "ROOT", root)
    # Leave headroom for both contrast and saturation increases.
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "testsrc2=s=640x360:d=3:r=30000/1001,eq=contrast=.65:saturation=.55",
                    "-f", "lavfi", "-i", "sine=f=240:d=3:r=48000",
                    "-f", "lavfi", "-i", "sine=f=1020:d=3:r=48000",
                    "-map", "0:v", "-map", "1:a", "-map", "2:a", "-c:v", "libx264", "-c:a", "aac",
                    folder / "game.mov"], check=True)
    return projects.read(folder)


def frame(path, t):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1",
                                   "-pix_fmt", "rgb24", "-f", "rawvideo", "-"])
    return np.frombuffer(raw, np.uint8).reshape((640, 360, 3)).astype(float)


def specs(path):
    return json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_entries", "stream=codec_name,duration,start_time,width,height",
        "-of", "json", path]))["streams"]


def tone(path, frequency):
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", path, "-vn", "-t", "1", "-ac", "1",
                                   "-ar", "8000", "-f", "f32le", "-"])
    fft = np.abs(np.fft.rfft(np.frombuffer(raw, "<f4")))
    return fft[frequency-2:frequency+3].max()


def test_mic_choice_changes_audible_tracks(recording, clip_config):
    paths = []
    for track in (1, 2):
        spec = dict(cuts=[dict(start=.5, end=2)], track=track)
        out = studio.request(clip_config, recording, "preview", spec)
        paths.append(clip_config["root"] / out["video"])
    assert tone(paths[0], 240) > 50 and tone(paths[0], 1020) < 1
    assert tone(paths[1], 240) > 50 and tone(paths[1], 1020) > 50


def test_twelve_fractional_cuts_keep_both_tracks_and_timing(recording, clip_config):
    cuts = [dict(start=1.111, end=1.642), dict(start=.062, end=.579)] * 6
    spec = dict(cuts=cuts, track=2, name="twelve")
    expected = 6 * (.531 + .517)
    out = studio.request(clip_config, recording, "save", spec)
    edited = recording.folder / "cuts" / (out["draft"] + "-source.mp4")
    streams = specs(edited)
    assert [s["codec_name"] for s in streams] == ["h264", "aac", "aac"]
    for s in streams:
        assert abs(float(s["duration"]) - expected) <= .075, streams
    out = studio.request(clip_config, recording, "preview", spec)
    preview = clip_config["root"] / out["video"]
    for s in specs(preview):
        assert abs(float(s["duration"]) - expected) <= .075


@pytest.mark.parametrize("start,effect_start", [(.063, 0), (0, .085)])
def test_minimum_cut_and_effect_survive_a_save_and_reopen(recording, clip_config, start, effect_start):
    # Decimal timestamps at the editor's limits can subtract to just below 0.5 / 0.15.
    cuts = [dict(start=start, end=round(start + .5, 3))]
    effects = [dict(type="flash", start=effect_start, end=round(effect_start + .15, 3))]
    spec = dict(name="limits", cuts=cuts, effects=effects)
    saved = studio.request(clip_config, recording, "save", spec)
    restored = studio.request(clip_config, recording, "open", {"draft": saved["draft"]})["edit"]
    assert restored["cuts"] == cuts
    assert restored["effects"] == effects
    preview = studio.request(clip_config, recording, "preview", restored)
    assert abs(meme.probe_duration(clip_config["root"] / preview["video"]) - .5) < .05


def test_reject_edits_one_millisecond_below_the_limit(recording, clip_config):
    with pytest.raises(ValueError, match="shorter"):
        studio.request(clip_config, recording, "preview", dict(cuts=[dict(start=.063, end=.562)]))
    with pytest.raises(SystemExit, match="0.15s"):
        studio.request(clip_config, recording, "preview",
                       dict(cuts=[dict(start=0, end=1)], effects=[dict(type="flash", start=.085, end=.234)]))


def test_each_effect_changes_pixels_at_its_cue_only(recording, clip_config):
    base = dict(cuts=[dict(start=.25, end=2.25)])
    plain = clip_config["root"] / studio.request(clip_config, recording, "preview", base)["video"]
    before, during = frame(plain, .25), frame(plain, .95)
    for kind in ("color_pop", "bw_moment", "zoom_in", "zoom_pulse", "punch_in", "vignette", "flash"):
        start = .89 if kind == "flash" else .5
        spec = {**base, "effects": [dict(start=start, end=1.4, type=kind)]}
        path = clip_config["root"] / studio.request(clip_config, recording, "preview", spec)["video"]
        delta = np.abs(frame(path, .95) - during).mean()
        control = np.abs(frame(path, .25) - before).mean()
        assert delta > 2 and control < 2, (kind, delta, control)


def test_motion_preview_in_project_with_filter_special_characters(recording, clip_config):
    spec = dict(cuts=[dict(start=.2, end=1.3)], frame="action", caption="hold on")
    out = studio.request(clip_config, recording, "preview", spec)
    assert frame(clip_config["root"] / out["video"], .5).std() > 25
