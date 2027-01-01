import json

import pytest

from storypipe import agent, db, meme, publish, scout, snapshots, stats, titles

GOOD = ("Never park on the tracks in GTA 6 ⚠️", "curiosity-warning")
HEAD = "clip: rec.mov\nstart: 0\nend: 10\ncaption: he had one job\n"
CFG = {"memes": {"tags": "#gta6 #gta"}, "music": {}, "publish": {}}


def draft(tmp_path, extra=""):
    path = tmp_path / "clip.md"
    path.write_text(HEAD + extra + "---\n")
    return path


def test_guide_covers_every_pattern_with_its_examples():
    guide = titles.guide()
    for pattern in titles.PATTERNS:
        assert guide.count(f"## {pattern}\n") == 1
    assert guide.count("https://www.youtube.com/watch?v=") == 9
    assert "Where this comes from" not in guide


@pytest.mark.parametrize("title,pattern,caption,error", [
    (*GOOD, "he had one job", None),
    ("Never kill a cop in GTA 6 🚫", "curiosity-warning", "he had one job", None),
    ("NEVER KILL RAYMOND IN GTA 6 😱", "curiosity-warning", "", "example"),
    ("never kill raymond in gta 6!! 😭", "curiosity-warning", "", "example"),
    ("Rockstar Really Thought of This - GTA6 👀", "hidden-detail", "", "example"),
    ("He had one job! 😭", "character-moment", "he had one job", "repeats the caption"),
    ("x" * 92, "hidden-detail", "", "91"),
    ("Jason <3 Lucia", "character-moment", "", "<"),
    ("Jason crashes 😭 #gta6", "character-moment", "", "hashtags"),
    ("Jason crashes", "best-pattern", "", "title_pattern"),
    ("Jason crashes", None, "", "title_pattern"),
    ("Jason crashes", "character-moment", "", "0 emojis"),
    ("Jason crashes 😭😂😱💀", "character-moment", "", "4 emojis"),
    ("Jason crashes 😭 😂 😱", "character-moment", "", None),
    ("x" * 90 + "😭", "hidden-detail", "", "92 characters"),
    ("two\nlines", "hidden-detail", "", "one line"),
    ("", "hidden-detail", "", "one line"),
    (None, "hidden-detail", "", "one line"),
])
def test_check(title, pattern, caption, error):
    if error is None:
        titles.check(title, pattern, caption)
    else:
        with pytest.raises(ValueError, match=error):
            titles.check(title, pattern, caption)


@pytest.mark.parametrize("text,count", [
    ("GTA 6 at 100%, 2 cops!", 0), ("❤️", 1), ("⚠️", 1), ("🇺🇸", 1), ("🤦🏽‍♂️", 1), ("👨‍👩‍👧", 1), ("1️⃣", 1), ("😭😭", 2), ("👀 🤯 ❤️‍🔥", 3),
])
def test_emojis_are_counted_as_seen(text, count):
    assert len(titles.emojis(text)) == count


def test_captions_cannot_copy_either_guide():
    assert meme.copies_example("never honk at this truck")
    assert meme.copies_example("rockstar actually thought of this 😭")
    assert not meme.copies_example("he left the bag on the roof")


def test_draft_to_upload_uses_the_title_on_youtube_only(tmp_path, monkeypatch):
    monkeypatch.setattr(meme.trending, "youtube_trending", lambda *a: [])
    info = meme.parse(draft(tmp_path, f"youtube_title: {GOOD[0]}\ntitle_pattern: {GOOD[1]}\n"))
    plain = meme.parse(draft(tmp_path))
    cfg = {**CFG, "review_dir": tmp_path}
    (tmp_path / "new.txt").write_text(meme.post_text(cfg, info, None))
    (tmp_path / "old.txt").write_text(meme.post_text(cfg, plain, None))
    new, old = publish.metadata(cfg, "new"), publish.metadata(cfg, "old")

    assert new["title"] == GOOD[0] + " #Shorts"
    assert old["title"] == "he had one job #Shorts"
    assert {k: new[k] for k in ("description", "tags", "caption")} == {k: old[k] for k in ("description", "tags", "caption")}
    assert publish.ig_caption(new) == publish.ig_caption(old) == "he had one job #gta6 #gta"
    text = (tmp_path / "new.txt").read_text()
    assert snapshots._caption_from_text(text, "tiktok") == ("he had one job #gta6 #gta", ["gta6", "gta"])


@pytest.mark.parametrize("line", ["youtube_title: " + "x" * 92, "youtube_title: a > b", "title_pattern: nope"])
def test_a_title_youtube_would_refuse_stops_the_render(tmp_path, line):
    with pytest.raises(SystemExit, match="title"):
        meme.parse(draft(tmp_path, line + "\n"))


def test_length_counts_the_title_as_it_is_uploaded(tmp_path):
    title = "a" * 40 + "\u2014" + "b" * 47 + " \U0001F62D"
    assert len(title) == 90
    with pytest.raises(ValueError, match="92 characters"):
        titles.check(title, "hidden-detail", "")
    with pytest.raises(SystemExit, match="92 characters"):
        meme.parse(draft(tmp_path, f"youtube_title: {title}\n"))


def test_hand_posts_match_by_title_or_caption(tmp_path):
    cfg = {**CFG, "review_dir": tmp_path, "work_dir": tmp_path / "work"}
    (tmp_path / "clip.txt").write_text(f"he had one job\n\n#gta6\n\n{publish.YOUTUBE_TITLE}{GOOD[0]}\n")
    assert stats.caption_titles(cfg, "clip", None) == {"he had one job", GOOD[0]}


def test_pattern_is_kept_with_the_post_and_grouped(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    cfg = {"work_dir": tmp_path / "work", "memes_dir": tmp_path, "scripts_dir": scripts,
           "tts": {"playback": 1.5, "backend": "kokoro"}}
    cfg["work_dir"].mkdir()
    info = meme.parse(draft(tmp_path, f"youtube_title: {GOOD[0]}\ntitle_pattern: {GOOD[1]}\n"))
    assert snapshots.creative_from_meme(info)["title_pattern"] == GOOD[1]
    assert stats.features(cfg)["clip"]["title_pattern"] == GOOD[1]
    assert snapshots._feature_row({"title_pattern": GOOD[1]})["title_pattern"] == GOOD[1]
    with db.connect(cfg) as con:  # a database from before the column
        con.execute("ALTER TABLE publish_snapshots DROP COLUMN title_pattern")
        con.execute("PRAGMA user_version = 5")
    with db.connect(cfg) as con:
        assert "title_pattern" in db._table_columns(con, "publish_snapshots")
        assert "title_pattern" in db._table_columns(con, "publish_snapshots_v")
    group, = stats.groups([{"privacy": "public", "views": 10, "title_pattern": GOOD[1]}])["title_pattern"]
    assert group["label"] == GOOD[1] and group["n"] == 1


def test_pattern_is_dropped_when_youtube_gets_the_caption(tmp_path):
    scripts = tmp_path / "scripts"
    scripts.mkdir()
    cfg = {"work_dir": tmp_path / "work", "memes_dir": tmp_path, "scripts_dir": scripts,
           "tts": {"playback": 1.5, "backend": "kokoro"}}
    cfg["work_dir"].mkdir()
    path = tmp_path / "clip.md"
    path.write_text(HEAD + f"youtube_title: \ntitle_pattern: {GOOD[1]}\n---\n")
    info = meme.parse(path)
    assert info["youtube_title"] == "" and info["title_pattern"] == GOOD[1]
    assert snapshots.creative_from_meme(info)["title_pattern"] is None
    live = stats.features(cfg)["clip"]
    assert live["feature_source"] == "live" and live["title_pattern"] is None
    assert stats.groups([{**live, "privacy": "public", "views": 10}])["title_pattern"] == []


def test_scout_retries_a_bad_title_then_falls_back(monkeypatch, capsys):
    prompts = []

    def replies(*rows):
        answers = iter(rows)
        monkeypatch.setattr(scout.llm, "ask",
                            lambda c, t, prompt, *a: prompts.append(prompt) or json.dumps(next(answers)))

    good = dict(title=GOOD[0], pattern=GOOD[1])
    copied = dict(title="NEVER KILL RAYMOND IN GTA 6 😱", pattern=GOOD[1])
    replies([copied], [good])
    assert scout.youtube_titles({}, "a train hits the car", ["he had one job"]) == [good]
    assert "a train hits the car" in prompts[0] and "is an example" in prompts[1]
    replies([good, good], [good])
    assert scout.youtube_titles({}, "crash", ["one", "two"]) == [None, None]
    assert "no YouTube title" in capsys.readouterr().out


def test_scout_caption_writer_sees_the_menu(monkeypatch):
    prompts = []
    answers = iter([["one", "two", "three", "four", "five"], {"best": 0}])
    monkeypatch.setattr(scout.llm, "ask", lambda c, t, prompt, *a: prompts.append(prompt) or json.dumps(next(answers)))
    assert scout.captions({}, {}, "crash", top_examples=[]) == ["one"]
    assert "## hidden-detail" in prompts[0] and "## curiosity-warning" in prompts[0]


@pytest.mark.parametrize("mine,returned,error", [
    ("", "", "one line"),
    ("", "youtube_title: Never park on the tracks in GTA 6 ⚠️\ntitle_pattern: curiosity-warning\n", None),
    ("youtube_title: mine\n", "youtube_title: theirs\n", "youtube_title changed"),
    ("youtube_title: mine\n", "youtube_title: mine\n", None),
])
def test_finish_memes_checks_the_title(tmp_path, monkeypatch, mine, returned, error):
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    for folder, name in (("soundeffects", "a.mp3"), ("reactions", "b.png")):
        (tmp_path / "assets" / folder).mkdir(parents=True)
        (tmp_path / "assets" / folder / name).touch()
    path = tmp_path / "clip.md"
    original = "clip: rec.mov\nstart: 0\nend: 10\ncaption:\n" + mine + "---\n"
    revised = HEAD + returned + "---\n1 | sfx:a.mp3\n1 | reaction:b.png\n"
    if error:
        with pytest.raises(ValueError, match=error):
            agent.apply_finished_draft(path, revised, original)
    else:
        assert agent.apply_finished_draft(path, revised, original) == revised
