import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from PIL import Image

from storypipe import dialogue, meme


@pytest.fixture
def voices(clip_config, tmp_path, monkeypatch):
    calls = []
    clip_config["work_dir"] = tmp_path

    class RecordingBackend:
        sample_rate = 24000

        def __init__(self, settings):
            self.settings = settings

        def speak(self, text, *, voice):
            calls.append((voice, text))
            return np.pad(np.full(12000, 0.2, dtype=np.float32), (2400, 2400)), []

    monkeypatch.setattr(dialogue, "KokoroBackend", RecordingBackend)
    return calls


def test_dialogue_is_timed_in_output_seconds_and_reuses_voices(draft, voices, clip_config, tmp_path):
    lines = "2 | F: I'm trying\n0.25 | M: What are you doing...\n3 | WAIT"
    parsed = draft(head="speed: 2", body=lines)
    assert parsed["beats"] == [(3, 4, "WAIT")]
    assert not meme.is_draft(tmp_path / "draft.md")
    wav = tmp_path / "speech.wav"
    for _ in range(2):
        spans = dialogue.synthesize(clip_config, parsed["dialogue"], parsed["duration"], wav)
    assert voices == [("am_michael", "What are you doing..."), ("af_heart", "I'm trying")]
    assert [(a, speaker) for a, _, speaker, _ in spans] == [(0.25, "M"), (2, "F")]
    samples, rate = sf.read(wav)
    assert not samples[:rate // 4].any()
    assert samples[rate // 2] > 0.1
    assert not samples[rate:2 * rate].any()
    assert samples[round(2.25 * rate)] > 0.1


@pytest.mark.parametrize("line", ["4 | M: Late", "-1 | F: Early", "1-2 | F: Range", "1 | M:", "1 | F: ???"])
def test_invalid_lines_are_reported(draft, line):
    with pytest.raises(SystemExit, match="needs"):
        draft(head="speed: 2", body=line)


@pytest.mark.parametrize("time, message", [(0.3, "overlaps"), (1.8, "extend the clip")])
def test_speech_is_never_cut_off(draft, voices, tmp_path, clip_config, time, message):
    parsed = draft(body=f"0 | M: Hey\n{time} | F: Hello", end=2)
    with pytest.raises(SystemExit, match=message):
        meme.build_cmd(clip_config, parsed, tmp_path, "out")


def test_dialogue_render_has_audio_and_two_subtitle_colors(draft, voices, tmp_path, render_clip):
    parsed = draft(head="speed: 2", body="0.2 | M: Hey\n1.2 | F: Hello", end=4)
    assert abs(render_clip(parsed) - 2) < 0.1
    out = tmp_path / "result.mp4"
    assert meme.audio_track_count(out) == 1
    for i, color in enumerate([(117, 220, 255), (255, 155, 201)]):
        pixels = np.asarray(Image.open(tmp_path / f"line{i}.png"))
        assert np.any(np.all(pixels[:, :, :3] == color, axis=2))


def test_preview_uses_unsaved_lines_and_checked_source(voices, tmp_path, clip_config, monkeypatch):
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    source = tmp_path / "game.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=640x360:duration=2", source],
                   check=True)
    text = "clip: missing.mov\nstart: 0\nend: 2\n---\n0.5 | F: Trying\n1 | sfx:missing.mp3"
    preview = meme.preview_dialogue(clip_config, source.name, text)
    assert preview.parent == Path("meme-preview")
    assert voices == [("af_heart", "Trying")]
    raw = subprocess.check_output(["ffmpeg", "-v", "error", "-i", tmp_path / preview, "-f", "f32le", "-ac", "1",
                                   "-ar", "24000", "-"])
    samples = np.frombuffer(raw, dtype=np.float32)
    assert np.max(np.abs(samples[:10000])) < 0.001
    assert np.max(np.abs(samples[12000:24000])) > 0.05


def _level(path, start, end, freq=220):
    out = subprocess.run(["ffmpeg", "-hide_banner", "-ss", str(start), "-to", str(end), "-i", path,
                          "-af", f"bandpass=f={freq}:w=40,volumedetect", "-f", "null", "-"],
                         capture_output=True, text=True).stderr
    return float(out.split("mean_volume:")[1].split("dB")[0])


def test_game_audio_dips_under_speech_but_stays_audible(draft, voices, tmp_path, render_clip, monkeypatch):
    # A 1 kHz tone at Kokoro's measured speech level (about -24 dB RMS), not the louder stub.
    tone = 0.09 * np.sin(2 * np.pi * 1000 * np.arange(12000) / 24000).astype(np.float32)
    monkeypatch.setattr(dialogue.KokoroBackend, "speak", lambda self, text, *, voice: (tone, []))
    parsed = draft(head="audio: game", body="1 | M: Hey", end=4)
    render_clip(parsed)
    out = tmp_path / "result.mp4"
    dip = _level(out, 3, 3.8) - _level(out, 1.15, 1.4)
    assert 4 < dip < 12, dip


def test_overlap_names_the_first_free_second(draft, voices, tmp_path, clip_config):
    # "Hey" at 0 runs 13680 samples at 24 kHz (0.57s after trimming), so the hint is seconds, not samples.
    parsed = draft(body="0 | M: Hey\n0.3 | F: Hello", end=2)
    with pytest.raises(SystemExit, match=r"Move it to 0\.57s or later"):
        meme.build_cmd(clip_config, parsed, tmp_path, "out")


def test_voices_off_keeps_subtitles_but_leaves_speech_out(draft, voices, tmp_path, render_clip, monkeypatch):
    tone = 0.09 * np.sin(2 * np.pi * 1000 * np.arange(12000) / 24000).astype(np.float32)
    monkeypatch.setattr(dialogue.KokoroBackend, "speak", lambda self, text, *, voice: (tone, []))
    parsed = draft(head="voices: off", body="1 | M: Hey", end=4)
    render_clip(parsed)
    out = tmp_path / "result.mp4"
    assert (tmp_path / "line0.png").exists()
    # The 1 kHz "voice" is no louder while its line is on screen than after it.
    assert _level(out, 1.15, 1.4, freq=1000) - _level(out, 3, 3.8, freq=1000) < 3


def test_voices_must_be_on_or_off(draft):
    with pytest.raises(SystemExit, match="voices must be on or off"):
        draft(head="voices: maybe", body="1 | M: Hey")
