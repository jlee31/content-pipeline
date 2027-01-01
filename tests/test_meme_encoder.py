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
    # Check the real machine independently. Some Mac VMs expose the codec but reject
    # even a single solid frame, including when VideoToolbox's allow_sw is on.
    probe = subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=size=360x640:rate=24",
                            "-frames:v", "1", "-c:v", "h264_videotoolbox", "-allow_sw", "1",
                            "-b:v", "14M", "-pix_fmt", "yuv420p", "-f", "null", "-"], capture_output=True)
    signed = b"x264" in (tmp_path / "result.mp4").read_bytes()
    if probe.returncode:
        assert any(marker in probe.stderr for marker in (
            b"Cannot create compression session", b"Unknown encoder 'h264_videotoolbox'",
            b"Unrecognized option 'allow_sw'")), probe.stderr
        assert signed, "an unavailable native encoder must fall back to x264"
    else:
        assert not signed, "a functioning native encoder must not fall back to x264"


def test_failed_hardware_open_reuses_the_edit_for_software(tmp_path, draft, clip_config, monkeypatch):
    clip_config["memes"].update(encoder="hardware", bitrate="14M")
    cmd = meme.build_cmd(clip_config, draft(), tmp_path, "out.mp4")
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        if len(calls) == 1:
            raise subprocess.CalledProcessError(187, args, stderr=b"[h264_videotoolbox] Cannot create compression session: -12908")
        return subprocess.CompletedProcess(args, 0)

    monkeypatch.setattr(subprocess, "run", run)
    assert meme.encode(clip_config, cmd) == "libx264"
    assert len(calls) == 2
    assert option(calls[0], "-c:v") == "h264_videotoolbox"
    assert option(calls[1], "-c:v") == "libx264"
    assert option(calls[1], "-filter_complex") == option(calls[0], "-filter_complex")
    assert calls[1][calls[1].index("-pix_fmt"):] == calls[0][calls[0].index("-pix_fmt"):]
    assert "-b:v" not in calls[1] and "-allow_sw" not in calls[1]
    assert clip_config["memes"]["encoder"] == "hardware"


@pytest.mark.parametrize("encoder", ["hardware", "software"])
def test_bad_input_is_never_retried(tmp_path, draft, clip_config, monkeypatch, encoder):
    clip_config["memes"].update(encoder=encoder, bitrate="14M")
    cmd = meme.build_cmd(clip_config, draft(), tmp_path, "out.mp4")
    calls = []

    def run(args, **kwargs):
        calls.append(args)
        raise subprocess.CalledProcessError(1, args, stderr=b"Could not decode input")

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError):
        meme.encode(clip_config, cmd)
    assert calls == [cmd]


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
