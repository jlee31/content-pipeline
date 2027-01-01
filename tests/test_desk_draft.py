"""Storydesk's Edit controls write clip drafts in JavaScript (desk/ui/draft.js) and storypipe renders them in Python.
These run the real JavaScript and read its output with the real parser."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from storypipe import meme
from storypipe.clean import human

ROOT = Path(__file__).resolve().parents[1]
pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="the draft editor's logic requires Node")

DRAFT = """clip: content/gta/recordings/x.mp4
start: 1:00
end: 1:12
caption: me when
---
4 | sfx:laugh.mp3
5-7 | NAILED IT
6 | M: What are you doing
8 | reaction:son.gif
"""


def js(code, draft=DRAFT):
    script = f"const D = require('./desk/ui/draft.js'); let d = {json.dumps(draft)}; {code}"
    return json.loads(subprocess.check_output(["node", "-e", script], cwd=ROOT, text=True))


@pytest.fixture
def parse(tmp_path, monkeypatch):
    for name in ("soundeffects/laugh.mp3", "reactions/son.gif"):
        path = tmp_path / "assets" / name
        path.parent.mkdir(parents=True)
        path.write_bytes(b"x")
    monkeypatch.setattr(meme, "ROOT", tmp_path)

    def read(text):
        path = tmp_path / "clip.md"
        path.write_text(text)
        return meme.parse(path)
    return read


def test_controls_write_a_draft_storypipe_reads(parse):
    got = parse(js("""
      d = D.set(d, 'caption', "my man said 'not today'\\n$& really");
      d = D.set(d, 'caption_style', 'badge'); d = D.set(d, 'size', 96); d = D.set(d, 'zoom', 1.25);
      d = D.set(d, 'cc', 'punchy'); d = D.set(d, 'mic', 'chipmunk');
      d = D.addCue(d, {at: 2.456, kind: 'sfx', value: 'laugh.mp3'});
      d = D.addCue(d, {at: 3, kind: 'f', value: "I'm   trying"});
      console.log(JSON.stringify(d));"""))
    assert got["caption"] == "my man said 'not today' $& really"
    assert (got["caption_style"], got["size"], got["zoom"], got["cc"], got["mic"]) == ("badge", 96, 1.25, "punchy", "chipmunk")
    assert [round(t, 2) for t, _ in got["sfx"]] == [4, 2.46]
    assert (3, "F", "I'm trying") in got["dialogue"]


def test_trimming_keeps_effects_on_the_same_footage(parse):
    before = parse(DRAFT)
    got = parse(js("d = D.retime(d, {start: 62.5}); console.log(JSON.stringify(d));"))
    assert (got["start"], got["end"], got["duration"]) == (62.5, 72, 9.5)
    assert [t + got["start"] for t, _ in got["sfx"]] == [t + before["start"] for t, _ in before["sfx"]]
    assert [(a, b) for a, b, _ in got["beats"]] == [(2.5, 4.5)]
    assert got["dialogue"][0][0] == 3.5
    assert got["reactions"][0][0] == 5.5


def test_trimming_the_front_takes_effects_on_that_footage_with_it(parse):
    before = parse(DRAFT)
    got = parse(js("d = D.retime(d, {start: 65.5}); console.log(JSON.stringify(d));"))
    assert got["sfx"] == []  # it was on 1:04
    assert [(a, b) for a, b, _ in got["beats"]] == [(0, 1.5)]  # 1:05-1:07, still showing when the clip opens
    assert got["dialogue"][0][0] + got["start"] == before["dialogue"][0][0] + before["start"]


def test_the_beat_drop_stays_inside_the_clip(parse, monkeypatch):
    monkeypatch.setattr(meme.sounds, "info", lambda cfg, name: name)
    song = "d = D.music(d, 'phonk', 11, false); "
    assert parse(js(song + "console.log(JSON.stringify(d));"))["drop"] == 11
    assert parse(js(song + "d = D.retime(d, {end: 68}); console.log(JSON.stringify(d));"))["drop"] == 7.9
    assert parse(js("d = D.music(d, 'phonk', 99, false); console.log(JSON.stringify(d));"))["drop"] == 11.9


def test_half_speed_moves_effects_and_going_back_restores_them(parse):
    slow = js("d = D.retime(d, {rate: 0.5}); console.log(JSON.stringify(d));")
    assert parse(slow)["sfx"][0][0] == 8 and parse(slow)["duration"] == 24
    back = js("d = D.retime(d, {rate: 1}); console.log(JSON.stringify(d));", slow)
    assert parse(back)["sfx"] == parse(DRAFT)["sfx"]
    assert "speed" not in back


def test_removing_and_editing_one_effect_leaves_the_rest(parse):
    got = parse(js("""
      const [sound, , line] = D.cues(d);
      d = D.editCue(d, line.line, {at: 1.5, kind: 'f', value: 'Nothing'});
      d = D.editCue(d, sound.line, null);
      console.log(JSON.stringify(d));"""))
    assert got["sfx"] == []
    assert got["dialogue"] == [(1.5, "F", "Nothing")]
    assert len(got["beats"]) == 1 and len(got["reactions"]) == 1


def test_a_voice_line_cut_off_by_a_trim_is_reported_before_the_render_refuses_it(parse):
    text, late = js("d = D.retime(d, {end: 65}); console.log(JSON.stringify([d, D.late(d).map((c) => c.kind)]));")
    assert late == ["text", "m", "reaction"]
    with pytest.raises(SystemExit):
        parse(text)


def test_music_and_clock():
    assert js("""
      d = D.music(d, 'phonk', '3.5', true);
      const on = D.fields(d);
      const off = D.fields(D.music(d, '', 0, false));
      console.log(JSON.stringify([on.sound, on.drop, on.audio, off.sound, off.drop, off.audio,
        D.clock(751.5), D.clock(3723.25), D.clock(9), D.seconds('12:31.5')]));""") == [
        "phonk", "3.5", "music", None, None, None, "12:31.5", "1:02:03.25", "0:09", 751.5]


def test_typed_number_keeps_a_trailing_decimal_for_beat_drop_fields():
    # Edit's beat-drop and cue-at fields call this on every keystroke. "3." must not become 3
    # or the redraw snaps the field and you can't type 3.5.
    assert js("""
      console.log(JSON.stringify([
        D.typedNumber('3.'), D.typedNumber('3.5'), D.typedNumber('0'), D.typedNumber(''),
        D.typedNumber('.'), D.typedNumber('-1'), D.typedNumber('12:31.5')]));""") == [
        None, 3.5, 0, None, None, None, None]


def test_a_late_sound_is_reported_like_a_late_voice(parse):
    text, late = js("""
      d = D.retime(d, {end: 63});
      console.log(JSON.stringify([d, D.late(d).map((c) => c.kind)]));""")
    assert late == ["sfx", "text", "m", "reaction"]
    with pytest.raises(SystemExit):
        parse(text)


def test_youtube_title_is_a_draft_header_field():
    # Edit's Caption tab writes youtube_title: through Draft.set, same path as caption.
    # Manual Storydesk edits are not emoji-checked; blank removes the line.
    got = js("""
      d = D.set(d, 'youtube_title', 'She survived THAT landing 😱🔥');
      d = D.set(d, 'title_pattern', 'curiosity-warning');
      const on = D.fields(d);
      const off = D.fields(D.remove(d, 'youtube_title'));
      console.log(JSON.stringify([on.youtube_title, on.title_pattern, off.youtube_title, off.title_pattern]));""")
    assert got == ["She survived THAT landing 😱🔥", "curiosity-warning", None, "curiosity-warning"]


def test_clearing_youtube_title_also_removes_title_pattern():
    # Mirrors Edit's setLine: a blank YouTube title drops both header fields so Stats does not
    # group a caption-only upload under a YouTube title pattern.
    got = js("""
      d = D.set(d, 'youtube_title', 'She survived THAT landing 😱🔥');
      d = D.set(d, 'title_pattern', 'curiosity-warning');
      d = D.remove(D.remove(d, 'youtube_title'), 'title_pattern');
      const f = D.fields(d);
      console.log(JSON.stringify([f.youtube_title, f.title_pattern, /youtube_title:/.test(d), /title_pattern:/.test(d)]));""")
    assert got == [None, None, False, False]

RAMPED = """clip: content/gta/recordings/x.mp4
start: 1:00
end: 1:12
ramp: 2-4 0.5x, 8-10 2x
caption: me when
---
6 | sfx:laugh.mp3
3.000-3.500 | sub: look out
6.000-7.250 | fx:punch_in 0.2000
"""


def test_speed_ranges_time_the_video_like_the_renderer(parse):
    got = js("const t = D.timing(d); console.log(JSON.stringify({...t, cue: t.seek(6), back: t.at(t.seek(6))}));", RAMPED)
    assert got["duration"] == pytest.approx(parse(RAMPED)["duration"]) == 13
    assert (got["cue"], got["back"]) == (4, 6)  # the slow part puts second 6 of the video at second 4 of the footage


def test_changing_a_speed_range_keeps_effects_on_their_footage(parse):
    text = js("console.log(JSON.stringify(D.retime(d, {ramps: []})));", RAMPED)
    assert "ramp:" not in text
    assert "\n4 | sfx: laugh.mp3" in text
    assert "\n3.000-3.500 | sub: look out" in text  # spoken words already count footage
    assert "\n4-5.25 | fx: punch_in" in text
    assert parse(text)["duration"] == 12


def test_trimming_moves_speed_ranges_and_spoken_words_with_the_footage(parse):
    text = js("console.log(JSON.stringify(D.retime(d, {start: 63, end: 69})));", RAMPED)
    got = parse(text)
    assert got["ramps"] == [(0, 1, 0.5), (5, 6, 2)]
    assert "\n0-0.5 | sub: look out" in text
    assert "\n2 | sfx: laugh.mp3" in text  # second 4 of the footage is now second 1, after the slow part
    assert js("console.log(JSON.stringify(D.timing(d, {start: 63, end: 69})));", RAMPED)["duration"] == got["duration"]


def test_title_length_matches_storypipe():
    for title in ("a\u2014b", "2 \u2013 5 ways", "plain \u26a0\ufe0f", "one \u2014 two\u2014three \U0001F62D",
                  "\u2014 he left \u2014", "wait \u2014, what \u2014!"):
        size = len(human(title).encode("utf-16-le")) // 2
        assert js(f"console.log(D.titleLength({json.dumps(title)}));") == size
