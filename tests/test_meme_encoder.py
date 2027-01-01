import subprocess
import sys

import pytest

from storypipe import config, meme


def option(cmd, name):
    return cmd[cmd.index(name) + 1]


def test_shipped_config_renders_clips_on_the_hardware_encoder(tmp_path, draft):
    cfg = config.load()
    cmd = meme.build_cmd(cfg, draft(), tmp_path, "out")
    assert option(cmd, "-c:v") == "h264_videotoolbox"
    assert option(cmd, "-b:v") == "14M"
    assert "-crf" not in cmd and "-preset" not in cmd


def test_software_setting_switches_back_to_x264(tmp_path, draft, clip_config):
    clip_config["memes"]["encoder"] = "software"
    cmd = meme.build_cmd(clip_config, draft(), tmp_path, "out")
    assert option(cmd, "-c:v") == "libx264" and option(cmd, "-crf") == "23"
    assert "-b:v" not in cmd


def test_unknown_encoder_is_refused(tmp_path, draft, clip_config):
    clip_config["memes"]["encoder"] = "hardwear"
    with pytest.raises(SystemExit, match="memes.encoder"):
        meme.build_cmd(clip_config, draft(), tmp_path, "out")


@pytest.mark.skipif(sys.platform != "darwin", reason="h264_videotoolbox is Mac-only")
def test_hardware_clip_renders_full_length_h264(tmp_path, draft, clip_config, render_clip):
    clip_config["memes"].update(encoder="hardware", bitrate="14M")
    assert abs(render_clip(draft("", "1 | LOOK", end=3)) - 3) < 0.1
    stream = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                                      "stream=codec_name,pix_fmt,width,height", "-of", "csv=p=0",
                                      tmp_path / "result.mp4"], text=True).strip()
    assert stream == "h264,360,640,yuv420p"
    assert b"x264" not in (tmp_path / "result.mp4").read_bytes()  # x264 signs its output


@pytest.mark.skipif(sys.platform != "darwin", reason="h264_videotoolbox is Mac-only")
def test_dialogue_preview_works_with_the_hardware_setting(tmp_path, monkeypatch, clip_config):
    clip_config["memes"].update(encoder="hardware", bitrate="14M")
    clip_config["work_dir"] = tmp_path / "work"
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=24", "-f", "lavfi",
                    "-i", "sine=f=220", "-t", "3", "-pix_fmt", "yuv420p", tmp_path / "clip.mp4"], check=True)
    monkeypatch.setattr("storypipe.dialogue.synthesize", fake_speech)
    preview = meme.preview_dialogue(clip_config, "clip.mp4", "start: 0\nend: 2\n---\n0.2 | M: hello there")
    assert abs(meme.media_duration(tmp_path / preview) - 2) < 0.1


def fake_speech(cfg, lines, duration, out):
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=1", "-ar", "48000", out], check=True)
    return [(0.2, 1.0, "M", "hello there")]
