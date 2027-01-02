"""Timed speed ranges (`ramp:`): math, draft parsing and real FFmpeg renders."""
import subprocess

import pytest

from storypipe import meme, ramp


def test_output_and_footage_are_inverse():
    ramps = ramp.parse("2-4 0.5x, 6-8 2", 10)
    assert ramps == [(2, 4, 0.5), (6, 8, 2)]
    # 2s at 1x, 2s of footage over 4s, 2s at 1x, 2s of footage over 1s, 2s at 1x
    assert ramp.output(ramps, 10) == pytest.approx(11)
    assert ramp.output(ramps, 3) == pytest.approx(4)
    for t in (0, 1.5, 2, 3.3, 4, 5, 6.5, 8, 9.9):
        assert ramp.footage(ramps, ramp.output(ramps, t), 10) == pytest.approx(t)


@pytest.mark.parametrize("text", ["2-4", "4-2 0.5x", "2-4 1x", "2-4 4.1x", "2-2.1 0.5x", "9-12 0.5x",
                                  "1-4 0.5x, 3-5 2x", "a-b 0.5x", "2-4 0.1x", "2-4 10x"])
def test_bad_ranges_are_refused(text):
    with pytest.raises(SystemExit):
        ramp.parse(text, 10)


@pytest.mark.parametrize("raw, cleaned", [
    ("20-28 1x", ""),
    ("20-28 1.0x", ""),
    ("20-28 1.00X", ""),
    (" 20-28  1x ", ""),
    ("2-4 0.5x, 20-28 1x", "2-4 0.5x"),
    ("2-4 0.5x, 20-28 1x, 30-32 2x", "2-4 0.5x, 30-32 2x"),
    ("2-4 0.5x", "2-4 0.5x"),
    ("", ""),
])
def test_drop_noop_ramps_strips_normal_speed(raw, cleaned):
    assert ramp.drop_noop_ramps(raw) == cleaned


def test_drop_noop_ramps_keeps_genuinely_invalid_speeds_for_parse():
    assert ramp.drop_noop_ramps("2-4 0.1x, 5-6 1x, 7-8 10x") == "2-4 0.1x, 7-8 10x"
    with pytest.raises(SystemExit, match="0.1x"):
        ramp.parse(ramp.drop_noop_ramps("2-4 0.1x"), 10)
    with pytest.raises(SystemExit, match="10x"):
        ramp.parse(ramp.drop_noop_ramps("2-4 10x"), 10)


@pytest.mark.parametrize("raw", [
    "2-4 0.5x # reset 1x",
    "2-4 0.5x 1",
    "not-a-range 1x",
])
def test_drop_noop_ramps_leaves_malformed_items_for_parse(raw):
    assert ramp.drop_noop_ramps(raw) == raw
    with pytest.raises(SystemExit):
        ramp.parse(raw, 10)


def test_normalize_revised_draft_rewrites_or_removes_ramp_header():
    from storypipe import agent

    only_noop = agent.normalize_revised_draft(
        "clip: test.mov\nstart: 0\nend: 40\nramp: 20-28 1x  # reset\ncaption: hi\n---\n"
    )
    assert "ramp:" not in only_noop
    assert "caption: hi" in only_noop

    commented = agent.normalize_revised_draft(
        "clip: test.mov\nstart: 0\nend: 40\nramp: 2-4 0.5x # keep this 1x\n---\n"
    )
    assert "ramp: 2-4 0.5x  #" in commented
    assert ramp.parse("2-4 0.5x", 40) == [(2.0, 4.0, 0.5)]

    mixed = agent.normalize_revised_draft(
        "clip: test.mov\nstart: 0\nend: 40\nramp: 2-4 0.5x, 20-28 1.0x, 30-32 2x\n---\n"
    )
    assert "ramp: 2-4 0.5x, 30-32 2x\n" in mixed


def test_draft_duration_counts_ramps_and_global_speed(draft):
    assert draft("speed: 4")["duration"] == pytest.approx(2)
    with pytest.raises(SystemExit):
        draft("speed: 4.1")
    assert draft("ramp: 2-4 0.5x")["duration"] == pytest.approx(10)
    assert draft("ramp: 2-4 0.5x\nspeed: 2")["duration"] == pytest.approx(5)
    assert draft("ramp: 0:02-0:06 2x")["duration"] == pytest.approx(6)


@pytest.fixture
def assets(tmp_path, monkeypatch):
    """assets/ is gitignored, so a clean checkout has no sound effects or reactions. Use stand-ins."""
    for folder, name in (("soundeffects", "vine-boom.mp3"), ("reactions", "son.png")):
        (tmp_path / "assets" / folder).mkdir(parents=True)
        (tmp_path / "assets" / folder / name).write_bytes(b"x")
    monkeypatch.setattr(meme, "ROOT", tmp_path)


def test_cues_keep_output_time_but_subtitles_follow_speech(draft, assets):
    parsed = draft("ramp: 0-2 0.5x", "5 | sfx:vine-boom.mp3\n3-3.5 | sub:hello")
    assert parsed["sfx"][0][0] == 5
    assert parsed["subwords"] == [dict(start=5, end=5.5, text="hello")]  # 0-2 doubles to 4s, then +1


def test_subtitles_use_source_time_and_effects_use_output_time(draft):
    parsed = draft("ramp: 0-2 0.5x\nspeed: 2", "3-4 | sub:hello\n1-2 | fx:zoom_pulse")
    assert parsed["subwords"] == [dict(start=2.5, end=3, text="hello")]
    assert parsed["effects"][0]["start"] == 1


def test_reaction_can_run_into_the_slowed_tail(draft, assets):
    parsed = draft("ramp: 6-8 0.5x", "8-10 | reaction:son.png")
    assert parsed["reactions"][0][:2] == (8, 10)


def _recording(path, seconds):
    """Video plus game and mic tracks, like an OBS recording."""
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=60",
                    "-f", "lavfi", "-i", "sine=f=220", "-f", "lavfi", "-i", "sine=f=660",
                    "-map", "0:v", "-map", "1:a", "-map", "2:a", "-t", str(seconds),
                    "-pix_fmt", "yuv420p", "-c:a", "aac", path], check=True)


def _duration(path, stream):
    """Matroska keeps each stream's length in a DURATION tag, like 00:00:09.000000000."""
    out = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", stream, "-show_entries",
                                   "stream_tags=DURATION", "-of", "csv=p=0", path], text=True)
    return meme.seconds(out.strip())


@pytest.mark.parametrize("rate, duration", [(2, 9), (4, 8.5)])
def test_render_stretches_video_and_every_audio_track(tmp_path, clip_config, draft, rate, duration):
    source = tmp_path / "rec.mkv"
    _recording(source, 12)
    parsed = draft(f"ramp: 1-3 0.5x, 5-7 {rate}x\nmic: normal\nframe: action", end=8)
    parsed.update(clip=source, start=2.0, end=10.0)
    ramped = tmp_path / "ramped.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-ss", "2", "-t", "8", "-i", source,
                    "-filter_complex", ";".join(ramp.filters(8, parsed["ramps"], [0, 1])),
                    "-map", "[rampv]", "-map", "[rampa0]", "-map", "[rampa1]", ramped], check=True)
    assert meme.audio_track_count(ramped) == 2
    for stream in ("v:0", "a:0", "a:1"):
        assert _duration(ramped, stream) == pytest.approx(duration, abs=0.1)
    out = tmp_path / "final.mp4"
    cmd = meme.build_cmd(clip_config, parsed, tmp_path, out, meme.src_size(source))
    assert str(source) in cmd and "[rampa1]" in cmd[cmd.index("-filter_complex") + 1]
    meme.encode(clip_config, cmd, timeout=120)
    assert meme.media_duration(out) == pytest.approx(parsed["duration"], abs=0.1)


def test_slow_range_shows_the_right_footage(tmp_path):
    """The frame at ramped time 3s is footage second 2 when 1-3 plays at half speed."""
    source = tmp_path / "rec.mkv"
    _recording(source, 6)
    item = dict(clip=source, start=0.0, end=6.0, ramps=ramp.parse("1-3 0.5x", 6))
    subprocess.run(["ffmpeg", "-v", "error", "-i", source,
                    "-filter_complex", ";".join(ramp.filters(6, item["ramps"], [])),
                    "-map", "[rampv]", tmp_path / "ramped.mkv"], check=True)

    def frame(path, t):
        return subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(t), "-i", path, "-frames:v", "1",
                                        "-vf", "scale=64:36", "-f", "rawvideo", "-pix_fmt", "gray", "-"])

    def diff(a, b):
        return sum(abs(x - y) for x, y in zip(a, b)) / len(a)

    shown = frame(tmp_path / "ramped.mkv", 3)
    assert diff(shown, frame(source, 2)) < diff(shown, frame(source, 3)) / 2
