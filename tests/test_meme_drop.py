import subprocess

import pytest

from storypipe import meme, sound


@pytest.fixture
def phonk(clip_config, fake_download):
    sound.fetch(clip_config, "u", 0, 4, "phonk", drop=2)


def graph(cmd):
    return cmd[cmd.index("-filter_complex") + 1]


@pytest.fixture
def command(tmp_path, draft, phonk, clip_config):
    def build(head):
        return meme.build_cmd(clip_config, draft("sound: phonk\n" + head), tmp_path, "out")
    return build


def test_parse_resolves_sound_and_drop(draft, phonk):
    parsed = draft("sound: phonk\ndrop: 3.5")
    assert parsed["sound"]["file"].name == "phonk.m4a"
    assert parsed["drop"] == 3.5


@pytest.mark.parametrize("head", ["drop: 2", "sound: phonk\ndrop: 9", "sound: nope",
                                 "sound: phonk\nspeed: 2\ndrop: 4"])
def test_parse_rejects_bad_sound_fields(head, draft, phonk):
    with pytest.raises(SystemExit):
        draft(head)


def test_drop_aligns_sound_and_muffles_build(command):
    filters = graph(command("drop: 3.5"))
    assert "adelay=1500|1500" in filters
    assert "lowpass=f=500:enable='lt(t,3.500)'" in filters
    assert "volume='if(lt(t,3.500),1,0.35)':eval=frame" in filters
    assert "volume='if(lt(t,3.500),0.5,1)':eval=frame" in filters
    assert "enable='between(t,3.500,3.580)'" in filters


def test_drop_earlier_than_sound_trims_sound_start(command):
    filters = graph(command("drop: 0.5"))
    assert "atrim=start=1.500" in filters and "adelay" not in filters


def test_drop_zero_has_no_muffle_or_flash(command):
    cmd = command("")
    assert "lowpass" not in graph(cmd) and "color=c=white" not in " ".join(cmd)


def test_sound_without_drop_keeps_gameplay_under_the_song(command):
    # The song is the main track from frame one; gameplay sits behind it the whole clip.
    assert "volume=0.35,apad,atrim=0:" in graph(command(""))


def test_audio_music_with_sound_drops_game_audio(command):
    assert "[0:a:0]" not in graph(command("audio: music"))


def test_plain_meme_command_unchanged(tmp_path, clip_config):
    path = tmp_path / "plain.md"
    path.write_text("clip: x\nstart: 0\nend: 8")
    parsed = meme.parse(path)
    parsed["clip"] = "x"
    cmd = meme.build_cmd(clip_config, parsed, tmp_path, "out")
    assert " ".join(cmd).replace(str(tmp_path), "DIR") == (
        'ffmpeg -y -hide_banner -loglevel error -ss 0.000 -t 8.000 -i x -loop 1 -i DIR/caption.png '
        '-filter_complex [0:v]setpts=(PTS-STARTPTS)/1.0,fps=24,setsar=1,scale=360:640:force_original_aspect_r'
        'atio=increase,crop=360:640[base];[base][1:v]overlay=0:0[v0];[0:a:0]asetpts=PTS-'
        'STARTPTS,loudnorm=I=-14:TP=-1.5:LRA=11,apad,atrim=0:8.000[game];[game]anull[a] -map [v0] -map [a] '
        '-c:v libx264 -preset medium -crf 23 -pix_fmt yuv420p -c:a aac -b:a 192k -ar 48000 -t 8.000 '
        '-movflags +faststart out'
    )


def test_short_sound_still_renders_full_length(tmp_path, fake_download, clip_config, draft, render_clip):
    sound.fetch(clip_config, "u", 0, 1.5, "short")
    assert abs(render_clip(draft("sound: short\ndrop: 2\naudio: music", end=6)) - 6) < 0.1
    duration = subprocess.check_output(["ffprobe", "-v", "error", "-select_streams", "a:0",
                                        "-show_entries", "stream=duration", "-of", "csv=p=0",
                                        tmp_path / "result.mp4"])
    assert abs(float(duration) - 6) < 0.1


def test_drop_render_runs_in_ffmpeg(phonk, draft, render_clip):
    render_clip(draft("sound: phonk\ndrop: 2", "1 | LOOK", end=6))


def test_post_text_credits_sound(monkeypatch, draft, phonk, clip_config):
    monkeypatch.setattr(meme.trending, "youtube_trending", lambda *_: [])
    assert "Sound: Some Phonk Song (Slowed)" in meme.post_text(clip_config, draft("sound: phonk"), None)


def test_music_only_meme_with_sfx_renders(tmp_path, draft, clip_config):
    # audio: music without sound: had an unconnected sidechain pad, so ffmpeg refused the graph
    parsed = draft("audio: music", end=4)
    parsed["clip"] = tmp_path / "input.mp4"
    hit = tmp_path / "hit.wav"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=24",
                    "-f", "lavfi", "-i", "sine=f=220", "-t", "4", "-pix_fmt", "yuv420p", parsed["clip"]], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=880:d=0.5", hit], check=True)
    parsed["sfx"] = [(1.0, hit)]
    out = tmp_path / "result.mp4"
    subprocess.run(meme.build_cmd(clip_config, parsed, tmp_path, out, game_audio=False), check=True, timeout=60)
    assert abs(meme.media_duration(out) - 4) < 0.1


@pytest.mark.parametrize("ext", ["jpeg", "jpg", "png", "gif"])
def test_reaction_image_render_finishes(ext, tmp_path, draft, render_clip, monkeypatch):
    # ffmpeg 9 never ends `-stream_loop -1 -t N -i photo.jpeg`; a JPEG reaction hung every render.
    from PIL import Image
    image = tmp_path / f"face.{ext}"
    photo = Image.effect_noise((480, 334), 64).convert("RGB")
    photo.paste("red", (140, 0, 340, 334))
    photo.save(image)
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    (tmp_path / "assets/reactions").mkdir(parents=True)
    image.rename(tmp_path / "assets/reactions" / image.name)
    parsed = draft(body=f"2 | reaction: {image.name}\n", end=4)
    assert parsed["reactions"], parsed
    assert abs(render_clip(parsed) - 4) < 0.2
    # Sample the rendered frame mid-cue. The whole photo shows, letterboxed on black, not cropped to fill.
    from PIL import ImageStat
    pixels = subprocess.check_output([
        "ffmpeg", "-v", "error", "-ss", "3", "-i", tmp_path / "result.mp4",
        "-frames:v", "1", "-pix_fmt", "rgb24", "-f", "rawvideo", "-",
    ])
    frame = Image.frombytes("RGB", (360, 640), pixels)

    def mean(x, y):
        return ImageStat.Stat(frame.crop((x, y, x + 24, y + 24))).mean

    r, g, b = mean(168, 308)
    assert r > 200 and max(g, b) < 60  # the red stripe in the middle
    for x in (8, 328):  # the noisy edges either side of it survive (a fill crop cuts them off)
        r, g, b = mean(x, 308)
        assert not (r > 200 and max(g, b) < 60) and max(r, g, b) > 40
    assert max(mean(168, 8)) < 20 and max(mean(168, 608)) < 20  # black bars above and below
