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


def test_voice_alias_and_override():
    from storypipe.voice import resolve_voice
    assert resolve_voice(CFG, None) == CFG["tts"]["voice"]
    assert resolve_voice(CFG, "Male") == CFG["tts"]["voices"]["male"]
    assert resolve_voice(CFG, "am_fenrir") == "am_fenrir"


def test_footage_pools_and_bg_header(tmp_path):
    assert set(CFG["footage"]) >= {"default", "gta6"}
    f = tmp_path / "x.md"
    f.write_text("title: AITA for X?\nhook: h\nbg: gta6\n---\nBody.")
    assert ingest.from_text(f)["bg"] == "gta6"


def test_scan_marks_dead_seconds_and_picks_loud_peaks():
    import numpy as np
    from storypipe import scan
    n = 120
    motion, bright, loud = np.full(n, 5.0), np.full(n, 100.0), np.full(n, -30.0) + np.random.default_rng(0).normal(0, 1, n)
    motion[0:20] = 0.1          # pause menu
    loud[60] = loud[61] = -5     # explosion
    loud[10] = 0                 # loud but in the menu -> ignored
    s, dead = scan.score(motion, bright, loud)
    assert dead[:20].all() and not dead[20:].any()
    m = scan.pick_moments(s, top=3, pre=10, post=5, min_score=3)
    assert len(m) == 1 and m[0]["start"] <= 60 <= m[0]["end"]
    scan.explain_moments(m, scan.score_components(motion, loud))
    assert m[0]["score_reason"].startswith("Loud audio")


def test_live_window_avoids_dead_stretch():
    import random
    from storypipe import scan
    data = {"duration": 200, "dead": list(range(0, 150))}
    for seed in range(5):
        start = scan.live_window(data, 40, random.Random(seed))
        assert start is not None and start >= 149
    assert scan.live_window({"duration": 200, "dead": list(range(200))}, 40, random.Random(0)) is None


def test_best_window_prefers_high_motion_stretch(tmp_path):
    import random

    import numpy as np

    from storypipe import scan
    cfg = {"work_dir": tmp_path}
    video = tmp_path / "rec.mkv"
    video.write_bytes(b"\0")
    motion = np.concatenate([np.full(100, 1.0), np.full(100, 10.0)])  # first half calm, second half busy
    np.savez_compressed(scan.signals_path(cfg, video), motion=motion, bright=np.full(200, 50.0), loud=np.full(200, -20.0))
    data = {"duration": 200, "dead": []}

    for seed in range(5):
        start = scan.best_window(cfg, video, data, 40, random.Random(seed))
        assert start is not None
        assert motion[int(start): int(start) + 40].mean() > 5  # lands in the busy half, not the calm one


def test_best_window_falls_back_without_signals(tmp_path):
    import random

    from storypipe import scan
    cfg = {"work_dir": tmp_path}
    video = tmp_path / "rec.mkv"
    video.write_bytes(b"\0")
    data = {"duration": 200, "dead": list(range(0, 150))}
    start = scan.best_window(cfg, video, data, 40, random.Random(0))
    assert start is not None and start >= 149  # same dead-avoidance guarantee as live_window


def test_meme_parse(tmp_path):
    from storypipe import meme
    f = tmp_path / "jet.md"
    f.write_text("clip: videos/gta6/a.mkv\nstart: 12:31.5\nend: 12:43.5\ncaption: when the cop says pull over\n"
                 "speed: 1.5\n---\n2 | WAIT FOR IT\n3-7 | BRO\n")
    m = meme.parse(f)
    assert m["id"] == "jet" and m["start"] == 751.5 and m["duration"] == 8.0 and m["size"] is None
    sized = tmp_path / "big.md"
    sized.write_text("clip: videos/gta6/a.mkv\nstart: 1\nend: 2\ncaption: hi\nsize: 96\n---\n")
    assert meme.parse(sized)["size"] == 96
    assert m["title"] == "when the cop says pull over" and m["layout"] == "fit"
    # first beat is cut off by the second; second is capped at the video end
    assert m["beats"] == [(2.0, 3.0, "WAIT FOR IT"), (3.0, 7.0, "BRO")]
    assert meme.seconds("1:02:03") == 3723
    f.write_text("clip: a.mkv\nstart: 0\nend: 10\n---\n2 | BRO\n2-4 | NAH\n")
    assert [b[0] for b in meme.parse(f)["beats"]] == [2.0, 2.0]  # same start, one ranged: no TypeError


def test_meme_parse_blank_keys_use_defaults_and_bad_values_fail(tmp_path):
    from storypipe import meme
    f = tmp_path / "d.md"
    f.write_text("clip: a.mkv\nstart: 1\nend: 9\ncaption:\nzoom:\nspeed:\naudio:\nlayout:\n---\n")
    m = meme.parse(f)
    assert (m["zoom"], m["speed"], m["audio"], m["layout"]) == (1.0, 1.0, "game", "fit")
    for bad in ("zoom: 0.8", "layout: full", "audio: none"):
        f.write_text(f"clip: a.mkv\nstart: 1\nend: 9\n{bad}\n---\n")
        with pytest.raises(SystemExit):
            meme.parse(f)


def test_meme_post_text_merges_trending_tags_up_to_cap(tmp_path, monkeypatch):
    from storypipe import meme, trending
    monkeypatch.setattr(trending, "youtube_trending",
                         lambda cfg, niche: ["#funny", "#fail", "#police", "#chase", "#viral", "#meme", "#clip", "#epic", "#extra"])
    cfg = {**CFG, "memes": {**CFG["memes"], "tags": "#gta6 #gta #gtavi #gaming #fyp"}}
    text = meme.post_text(cfg, {"title": "when the cop says pull over"}, None)
    lines = text.strip().split("\n\n")
    tags = lines[1].split()
    assert tags[:5] == ["#gta6", "#gta", "#gtavi", "#gaming", "#fyp"]
    assert len(tags) == 5 + 8  # cap adds 8 more on top of the static ones, "#extra" dropped
    assert "#extra" not in tags


def test_meme_cmd_fit_with_beats_and_game_audio(tmp_path):
    from PIL import Image

    from storypipe import meme
    f = tmp_path / "m.md"
    f.write_text("clip: a.mkv\nstart: 10\nend: 20\ncaption: hi\n---\n1 | YO\n")
    cmd = meme.build_cmd(CFG, meme.parse(f), tmp_path, tmp_path / "o.mp4")
    graph = cmd[cmd.index("-filter_complex") + 1]
    w, h = CFG["video"]["width"], CFG["video"]["height"]
    assert f"crop={w}:{h}" in graph and "boxblur" not in graph
    assert "enable='between(t,1.000,3.000)'" in graph and "loudnorm" in graph
    assert cmd[cmd.index("-map") + 1] == "[v1]" and (tmp_path / "caption.png").exists()
    cap = Image.open(tmp_path / "caption.png")
    assert cap.mode == "RGBA"
    # the old fit layout was a solid white bar across the top; the overlay leaves that region clear
    assert cap.getpixel((0, 0))[3] == 0
    assert cap.getpixel((8, 40))[3] == 0
    assert cap.getextrema()[3][1] > 0


def test_thumbnail_skips_black_for_a_bright_frame(tmp_path):
    import shutil
    import subprocess

    from PIL import Image, ImageStat

    from storypipe.render import thumbnail

    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg missing")
    video = tmp_path / "clip.mp4"
    bright = "color=c=white:s=160x160:d=1:r=10,drawbox=x=0:y=0:w=36:h=160:color=black:t=fill"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error",
         "-f", "lavfi", "-i", "color=c=black:s=160x160:d=1:r=10",
         "-f", "lavfi", "-i", bright,
         "-filter_complex", "[0][1]concat=n=2:v=1:a=0",
         "-c:v", "libx264", "-g", "1", "-pix_fmt", "yuv420p", str(video)],
        check=True,
    )
    dest = tmp_path / "thumb.jpg"
    thumbnail(video, dest, at=0.25)
    mean = ImageStat.Stat(Image.open(dest).convert("L")).mean[0]
    assert mean > 140



def test_long_fast_script_headers(tmp_path):
    from storypipe.voice import length_range
    f = tmp_path / "x.md"
    f.write_text("title: AITA for X?\nid: x-long\nspeed: 2\nlength: 90-150\n---\nBody.")
    s = ingest.from_text(f)
    assert s["id"] == "x-long" and s["speed"] == 2.0 and length_range(CFG, s) == [90.0, 150.0]
    assert length_range(CFG, {"length": None}) == (CFG["length"]["min"], CFG["length"]["max"])


def test_posted_ledger_skips_and_clears_review(tmp_path):
    cfg = {"posted_file": tmp_path / "posted.txt", "review_dir": tmp_path, "work_dir": tmp_path / "work"}
    (tmp_path / "a.mp4").write_text("")
    (tmp_path / "a.txt").write_text("")
    assert config.done(cfg, "a") and not config.done(cfg, "b")
    assert config.mark_posted(cfg, ["a", "b"]) == ["a", "b"]
    assert config.mark_posted(cfg, ["a"]) == []
    assert not (tmp_path / "a.mp4").exists() and not (tmp_path / "a.txt").exists()
    assert config.done(cfg, "a") and config.done(cfg, "b")


def test_human_drops_em_and_en_dashes():
    from storypipe.clean import human
    assert human("I said no \u2014 and she left") == "I said no, and she left"
    assert human("steps 2\u20135") == "steps 2-5"
    assert human("wait\u2014what?") == "wait, what?"
    assert human("\u2014 hey") == "hey"


def test_meme_batch_skips_caption_less_drafts(tmp_path, monkeypatch):
    from storypipe import meme
    (tmp_path / "draft.md").write_text("clip: a.mkv\nstart: 1\nend: 9\ncaption: \n---\n")
    (tmp_path / "done.md").write_text("clip: a.mkv\nstart: 1\nend: 9\ncaption: me when\n---\n")
    ran = []
    monkeypatch.setattr(meme, "done", lambda cfg, stem: False)
    monkeypatch.setattr(meme, "run", lambda cfg, f: ran.append(f.name) or 8.0)
    meme.batch({**CFG, "memes_dir": tmp_path, "projects_dir": tmp_path / "projects"})
    assert ran == ["done.md"]


def test_reaction_face_blank_caption_is_not_a_draft(tmp_path):
    from storypipe import meme
    face = tmp_path / "face.md"
    face.write_text("clip: a.mkv\nstart: 1\nend: 9\ncaption:\nformat: reaction-face\n---\n")
    bare = tmp_path / "bare.md"
    bare.write_text("clip: a.mkv\nstart: 1\nend: 9\ncaption:\n---\n")
    assert meme.is_draft(face) is False
    assert meme.is_draft(bare) is True


def test_preview_allows_empty_reaction_face_caption(tmp_path, monkeypatch):
    from storypipe import meme

    def src_size(path):
        raise SystemExit("render-started")

    monkeypatch.setattr(meme, "ROOT", tmp_path)
    monkeypatch.setattr(meme, "src_size", src_size)
    (tmp_path / "a.mp4").write_bytes(b"x")
    cfg = {"work_dir": tmp_path / "work"}
    with pytest.raises(SystemExit, match="render-started"):
        meme.preview_caption(cfg, "clip: a.mp4\nstart: 0\nend: 1\nformat: reaction-face\ncaption:\n")
    with pytest.raises(SystemExit, match="Add a caption before previewing it"):
        meme.preview_caption(cfg, "clip: a.mp4\nstart: 0\nend: 1\ncaption:\n")


def test_preview_caption_forces_software_encoder(tmp_path, monkeypatch, clip_config):
    """Hardware VideoToolbox flags break Linux ffmpeg; caption preview must not use them."""
    from storypipe import meme
    import subprocess

    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=white:s=320x180:d=1",
                    "-pix_fmt", "yuv420p", clip], check=True)
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    monkeypatch.setattr(meme, "src_size", lambda path: (320, 180))
    cfg = {**clip_config, "work_dir": tmp_path / "work",
           "memes": {**clip_config["memes"], "encoder": "hardware", "bitrate": "8M"}}
    seen = {}

    def capture(cmd, **kw):
        seen["cmd"] = cmd
        raise SystemExit("stopped-before-ffmpeg")

    monkeypatch.setattr(meme.subprocess, "run", capture)
    with pytest.raises(SystemExit, match="stopped-before-ffmpeg"):
        meme.preview_caption(cfg, f"clip: {clip.name}\nstart: 0\nend: 1\ncaption: hello\n")
    assert "libx264" in seen["cmd"]
    assert "h264_videotoolbox" not in seen["cmd"]
    assert "allow_sw" not in seen["cmd"]


def test_run_creates_nested_review_dir(tmp_path, monkeypatch, clip_config):
    from storypipe import meme
    import subprocess

    clip = tmp_path / "clip.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=1",
                    "-f", "lavfi", "-i", "sine=f=440:d=1", "-pix_fmt", "yuv420p", clip], check=True)
    draft = tmp_path / "clip.md"
    draft.write_text(f"clip: {clip.name}\nstart: 0\nend: 0.8\ncaption: hi\n---\n")
    monkeypatch.setattr(meme, "ROOT", tmp_path)
    cfg = {**clip_config, "work_dir": tmp_path / "work", "review_dir": tmp_path / "output" / "review",
           "memes": {**clip_config["memes"], "encoder": "software"}}
    assert not (tmp_path / "output").exists()
    meme.run(cfg, draft)
    assert (tmp_path / "output" / "review" / "clip.mp4").is_file()


def test_clean_keeps_rn_the_nurse():
    from storypipe import clean
    ab = CFG["abbreviations"]
    assert clean.expand("I am an RN, idk rn", ab) == "I am an RN, I don't know right now"


def test_clean_drops_markdown_only_lines():
    from storypipe import clean
    assert clean.paragraphs("Real line\n\n***\n\n___", CFG) == ["Real line"]
