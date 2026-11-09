from types import SimpleNamespace as T

import pytest

from storypipe import captions, clean, config, ingest
from storypipe.tts.kokoro_backend import merge_tokens

CFG = config.load()


def test_speakable_expands_reddit_shorthand():
    s = clean.speakable("AITA? My BF (25M) works 10-12 hours w/ his MIL at home/work tbh", CFG)
    assert s == ("Am I the a-hole? My boyfriend, a 25 year old man, works 10 to 12 hours "
                 "with his mother-in-law at home or work to be honest")


def test_speakable_keeps_sentence_start_capital():
    assert clean.speakable("I left. Tbh it was fine.", CFG) == "I left. To be honest it was fine."


def test_speakable_leaves_normal_words_alone():
    # "rn" / "esh" must only match whole words
    assert clean.speakable("Fresh corn is great", CFG) == "Fresh corn is great"


def test_paragraphs_drop_edits_and_flair():
    body = "Not the A-hole\nEdit: thanks all\n\nFirst para.\n\nUPDATE - she left\n\nSecond para."
    assert clean.paragraphs(body, CFG) == ["First para.", "Second para."]


def tok(text, ws, s, e):
    return T(text=text, whitespace=" " if ws else "", start_ts=s, end_ts=e)


def test_merge_tokens_glues_punctuation_and_symbols():
    tokens = [tok("woman", False, 1.0, 1.5), tok(",", True, 1.5, 1.6),
              tok("$", False, None, None), tok("200", False, 1.6, 2.0), tok(".", False, 2.0, 2.1)]
    words = merge_tokens(tokens, offset=10)
    assert [w["text"] for w in words] == ["woman,", "$200."]
    assert words[0]["start"] == 11.0 and words[1]["end"] == 12.1


def test_chunks_break_at_sentence_end():
    ws = [{"text": t} for t in ["I", "said", "no.", "She", "cried", "and", "left"]]
    assert [[w["text"] for w in c] for c in captions.chunk_words(ws, 3)] == \
        [["I", "said", "no."], ["She", "cried", "and"], ["left"]]


def test_timeline_covers_whole_duration_without_overlap():
    ws = [{"text": "a", "start": 1.0, "end": 1.2}, {"text": "b.", "start": 1.3, "end": 1.6},
          {"text": "c", "start": 3.0, "end": 3.4}]
    chunks = captions.chunk_words(ws, 3)
    ev = captions.timeline(ws, chunks, start_at=0.5, duration=5.0)
    assert ev[0][0] == 0 and ev[-1][1] == 5.0
    for (_, end, *_), (start, *_) in zip(ev, ev[1:]):
        assert end == pytest.approx(start)
    # "b." is held at most MAX_HOLD after it ends, then blank until "c"
    b = next(e for e in ev if e[2] == 0 and e[3] == 1)
    assert b[1] == pytest.approx(1.6 + captions.MAX_HOLD)


@pytest.mark.parametrize("url", [
    "https://www.reddit.com/r/AmItheAsshole/comments/1abc2de/aita_for_something/",
    "https://old.reddit.com/r/tifu/comments/1abc2de/tifu/?utm_source=share",
    "https://redd.it/1abc2de",
])
def test_post_id(url):
    assert ingest.post_id(url) == "1abc2de"


def test_from_post_unescapes_html():
    post = {"id": "x1", "permalink": "/r/a/comments/x1/t/", "subreddit": "a", "author": "u",
            "score": 5, "title": "Me &amp; my MIL", "selftext": "Hi &gt; there​"}
    s = ingest.from_post(post)
    assert s["title"] == "Me & my MIL" and s["body"] == "Hi > there"


def test_from_text_reads_title_and_body(tmp_path):
    f = tmp_path / "s.md"
    f.write_text("# AITA for X?\nNot the A-hole\n\nBody here.")
    s = ingest.from_text(f)
    assert s["title"] == "AITA for X?" and s["id"] == "aita-for-x" and "Body here." in s["body"]


def test_guess_subreddit_from_title():
    assert ingest.guess_subreddit("TIFU by x") == "tifu"
    assert ingest.guess_subreddit("AITA for y?") == "AmItheAsshole"
    assert ingest.guess_subreddit("My neighbor stole my cat") == "AskReddit"


def _stage_files(tmp_path, music):
    d = tmp_path / "s"
    d.mkdir()
    config.write_json(d / "bg.json", {"file": "bg.mp4", "start": 5, "duration": 30, "music": music})
    config.write_json(d / "words.json", {"duration": 30.0, "title_end": 3.0, "words": []})
    return d


def test_render_without_music_maps_voice_only(tmp_path):
    from storypipe import render
    cmd = render.build_cmd(CFG, _stage_files(tmp_path, None), tmp_path / "out.mp4")
    assert cmd[cmd.index("-map", cmd.index("-map") + 1) + 1] == "3:a"
    assert "amix" not in " ".join(cmd)


def test_render_with_music_loops_and_mixes(tmp_path):
    from storypipe import render
    cmd = render.build_cmd(CFG, _stage_files(tmp_path, {"file": "song.mp3", "start": 12.0}), tmp_path / "o.mp4")
    i = cmd.index("song.mp3")
    assert cmd[i - 5:i] == ["-stream_loop", "-1", "-ss", "12.0", "-i"]
    graph = cmd[cmd.index("-filter_complex") + 1]
    assert "amix=inputs=2:duration=first" in graph and "afade=t=out:st=28.000" in graph


def test_script_file_header(tmp_path):
    f = tmp_path / "x.md"
    f.write_text("title: AITA for X?\nhook: My mom sold my car.\npart: 2/3\nsource: stories/x.md\n---\nBody one.\n\nWould you forgive her?")
    s = ingest.from_text(f)
    assert s["id"] == "aita-for-x-p2" and s["hook"] == "My mom sold my car." and s["part"] == "2/3"
    assert s["subreddit"] == "AmItheAsshole" and s["body"].startswith("Body one.")


def test_plain_story_with_dashes_is_not_a_header(tmp_path):
    f = tmp_path / "y.md"
    f.write_text("TIFU by x\nfirst line\n---\nmore")
    s = ingest.from_text(f)
    assert s["title"] == "TIFU by x" and s["hook"] is None and "---" in s["body"]
