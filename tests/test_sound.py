import json

import pytest

from storypipe import meme, sound


@pytest.fixture
def cfg(tmp_path):
    return {"sounds": {"dir": tmp_path}}


def test_fetch_trims_range_and_writes_sidecar(cfg, fake_download):
    out = sound.fetch(cfg, "https://youtu.be/x", 2.0, 7.5, name="phonk", drop=4.0)
    assert out.name == "phonk.m4a"
    assert abs(meme.media_duration(out) - 5.5) < 0.15
    assert json.loads(out.with_suffix(".json").read_text()) == {
        "url": "https://youtu.be/x", "title": "Some Phonk Song (Slowed)", "start": 2.0, "end": 7.5, "drop": 2.0}


def test_default_name_is_slug_of_title_and_drop_defaults_to_zero(cfg, fake_download):
    out = sound.fetch(cfg, "u", 0, 3)
    assert out.stem == "some-phonk-song-slowed"
    assert sound.info(cfg, out.stem)["drop"] == 0.0


def test_rejects_bad_ranges(cfg, fake_download):
    for start, end, drop in [(5, 5, None), (5, 2, None), (2, 6, 7), (2, 6, 1), (0, 61, None)]:
        with pytest.raises(SystemExit):
            sound.fetch(cfg, "u", start, end, name="x", drop=drop)


def test_songs_stop_at_a_minute(cfg, fake_download):
    # YouTube blocks a Short worldwide when claimed music in it runs past one minute.
    with pytest.raises(SystemExit, match="up to 60 seconds"):
        sound.fetch(cfg, "u", 0, 61, name="x")


def test_refuses_overwrite_without_force(cfg, fake_download):
    sound.fetch(cfg, "u", 0, 3, name="x")
    with pytest.raises(SystemExit, match="exists"):
        sound.fetch(cfg, "u", 0, 3, name="x")
    sound.fetch(cfg, "u", 0, 4, name="x", force=True)


def test_info_accepts_name_with_or_without_extension_and_errors_when_missing(cfg, fake_download):
    sound.fetch(cfg, "u", 0, 3, name="x")
    assert sound.info(cfg, "x")["file"] == sound.info(cfg, "x.m4a")["file"]
    with pytest.raises(SystemExit, match="sound not found"):
        sound.info(cfg, "nope")


def test_end_past_video_length_is_a_clear_error(cfg, fake_download):
    with pytest.raises(SystemExit, match="past the end"):
        sound.fetch(cfg, "u", 8, 12, name="x")


def test_local_file_imports_without_downloading(cfg, tmp_path, monkeypatch):
    import subprocess
    monkeypatch.setattr(sound, "download", lambda *a: pytest.fail("local file must not download"))
    src = tmp_path / "Tiki tiki (slowed) - Artist.mp3"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=440:d=10", src], check=True)
    out = sound.fetch(cfg, str(src), 1, 9, drop=3)
    assert out.stem == "tiki-tiki-slowed-artist"
    assert abs(meme.media_duration(out) - 8) < 0.15
    assert json.loads(out.with_suffix(".json").read_text()) == {
        "url": str(src), "title": "Tiki tiki (slowed) - Artist", "start": 1, "end": 9, "drop": 2}
