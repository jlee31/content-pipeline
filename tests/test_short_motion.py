import subprocess

import numpy as np
import pytest

from storypipe import meme


@pytest.fixture
def footage(tmp_path):
    # White square moving at the far left, a hard cut, then the right side of a blue scene.
    path = tmp_path / "shot's clips.mov"
    graph = ("color=black:s=640x360:r=24:d=2[bg];color=white:s=70x70:r=24:d=2[box];"
             "[bg][box]overlay=x='54+28*t':y=130[a];"
             "color=blue:s=640x360:r=24:d=2[bg2];color=white:s=70x70:r=24:d=2[b2];"
             "[bg2][b2]overlay=x='524-25*t':y=130[b];[a][b]concat=n=2:v=1:a=0")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", graph, "-pix_fmt", "yuv420p", path],
                   check=True)
    return path


def test_action_frame_tracks_subject_across_cuts(tmp_path, draft, clip_config, footage):
    item = draft("frame: action", end=4)
    item["clip"] = footage
    out = tmp_path / "out.mp4"
    subprocess.run(meme.build_cmd(clip_config, item, tmp_path, out, src=(640, 360), game_audio=False),
                   check=True, timeout=30)
    for t in (0.5, 1.7, 2.25, 3.7):
        gray = subprocess.check_output(["ffmpeg", "-v", "error", "-ss", str(t), "-i", out,
                                        "-frames:v", "1", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        y, x = np.where(np.frombuffer(gray, np.uint8).reshape(640, 360) > 190)
        assert len(x) > 10000 and 65 < x.mean() < 295


def test_scenes_do_not_mistake_a_pan_for_a_cut(footage):
    from storypipe import short_motion
    assert short_motion.scenes(footage, 4) == [2.0]


def test_punch_beats_ignore_stationary_audio_and_stay_in_range():
    from storypipe import short_motion
    assert short_motion.emphasis_times([1] * 50) == []
    assert short_motion.emphasis_times([0] * 5 + [8] * 4 + [0] * 46 + [7]) == [1, 11]


def test_impact_in_second_range_moves_to_output_time(tmp_path):
    from storypipe import short_motion
    path = tmp_path / "hit.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "aevalsrc=if(between(t\\,5.0\\,5.2)\\,sin(660*2*PI*t)\\,0):d=8", path], check=True)
    edits = [{"start": 6, "end": 8}, {"start": 4, "end": 6}]
    assert short_motion.impacts(path, edits, 1) == [3]


def test_dark_camera_cut_with_shared_color_palette(tmp_path):
    from storypipe import short_motion
    video = tmp_path / "angle.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i",
                    "color=black:s=640x360:d=1,drawbox=0:0:380:360:color=0x252525:t=fill[a];"
                    "color=black:s=640x360:d=1,drawbox=380:0:260:360:color=0x252525:t=fill[b];"
                    "[a][b]concat=n=2:v=1:a=0", video], check=True)
    # The luma histograms overlap, but the two compositions are inverses.
    assert short_motion.scenes(video, 2) == [1]
