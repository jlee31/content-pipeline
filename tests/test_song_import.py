"""Songs dropped in assets/music/ import their loudest minute without a start and end."""
import json
import subprocess

import pytest

from storypipe import meme, sound


def test_best_part_starts_before_the_drop():
    levels = [-40.0] * 120 + [-10.0] * 80 + [-30.0] * 40
    start, end, drop = sound.best_part(levels, 240)
    assert drop == 120 and (start, end) == (110, 170)


def test_short_song_uses_all_of_it():
    assert sound.best_part([-20.0] * 45, 45.2) == (0, 45.2, 0)


@pytest.mark.parametrize("stem, name", [
    ("Harry Styles - Sign of the Times (Lyrics) 48KBPS", "harry-styles-sign-of-the-times"),
    ("Tiki tiki (slowedpt.2) - Qmiir [edit audio]", "tiki-tiki-qmiir"),
    ("(Lyrics)", "song"),
])
def test_song_names(stem, name):
    assert sound.song_name(stem) == name


@pytest.fixture
def songs(tmp_path, monkeypatch):
    monkeypatch.setattr(sound, "ROOT", tmp_path)
    folder = tmp_path / "assets" / "music"
    folder.mkdir(parents=True)
    path = folder / "Some Artist - Big Song (Lyrics) 128KBPS.mp3"
    # 50 quiet seconds, then 40 loud ones: the import should start just before the jump
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=f=330:d=90", "-af",
                    "volume='if(lt(t,50),0.02,0.9)':eval=frame", path], check=True)
    return {"sounds": {"dir": tmp_path / "assets" / "sounds"}}, path


def test_sync_imports_new_songs_once(songs, capsys):
    cfg, path = songs
    assert sound.pending(cfg) == [path]
    assert sound.sync(cfg) == 0
    out = cfg["sounds"]["dir"] / "some-artist-big-song.m4a"
    meta = json.loads(out.with_suffix(".json").read_text())
    assert meta["url"] == "assets/music/" + path.name
    assert meta["start"] == pytest.approx(30, abs=0.1)
    assert meta["end"] == pytest.approx(90, abs=0.1)
    assert meta["drop"] == pytest.approx(20, abs=1)
    assert abs(meme.media_duration(out) - 60) < 0.2
    assert sound.pending(cfg) == []
    assert sound.sync(cfg) == 0 and "No new songs" in capsys.readouterr().out


def test_sync_keeps_an_existing_name(songs):
    cfg, path = songs
    cfg["sounds"]["dir"].mkdir(parents=True)
    (cfg["sounds"]["dir"] / "some-artist-big-song.json").write_text('{"url": "elsewhere"}')
    sound.sync(cfg)
    assert (cfg["sounds"]["dir"] / "some-artist-big-song-2.m4a").is_file()
