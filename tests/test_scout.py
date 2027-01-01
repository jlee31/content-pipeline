import sqlite3
import json

import pytest

from storypipe import meme, scout


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setattr(scout, "probe_duration", lambda video: 600)
    cfg = {"work_dir": tmp_path, "memes_dir": tmp_path / "memes"}
    return cfg, tmp_path / "2026-12-03 01-14-12.mov"


def test_draft_names_overlap_and_no_overwrite(ctx):
    cfg, video = ctx
    name = scout.draft_name(video, 4122)
    assert name == "2026-12-03-01-14-12-4122"
    path = scout.write_meme(scout.free_path(cfg, name), video, 0, 30)
    assert meme.is_draft(path)
    assert scout.free_path(cfg, name).stem == name + "-2"
    assert scout.covered(cfg, video, 2, 32)
    assert not scout.covered(cfg, video, 15, 45)
    with pytest.raises(FileExistsError):
        scout.write_meme(path, video, 0, 15)


def test_keepers_prefer_flags_and_high_scores(ctx, monkeypatch):
    cfg, video = ctx
    scanfile = scout.scan.scan_path(cfg, video)
    scanfile.parent.mkdir()
    scanfile.touch()
    monkeypatch.setattr(scout.scan, "scan", lambda *a: {"duration": 600})
    moments = [dict(peak=t, clip_score=s, start=t-5, end=t+5) for t,s in [(10,84),(50,60),(100,72)]]
    monkeypatch.setattr(scout.clip_review, "review", lambda *a: {"moments": moments})
    marks = [dict(t=t, note="lol", end=e) for t,e in [(11,None),(500,520)]]
    monkeypatch.setattr(scout.flags, "load", lambda *a: marks)
    monkeypatch.setattr(scout.flag_window, "resolve", lambda c,v,f,*a: (f["t"], f["end"] or f["t"]+30))
    monkeypatch.setattr(scout, "probe_duration", lambda v: 600)
    picks = scout.keepers(cfg, video)
    assert len(picks) == 3 and picks[0]["note"] == "lol"
    assert [(p["peak"], p.get("score")) for p in scout.keepers(cfg, video, floor=0)] == [
        (11, 84), (50, 60), (100, 72), (500, None)]
    assert [p["peak"] for p in scout.keepers(cfg, video, only_flags=True)] == [11,500]


KEEPER = dict(peak=15, start=0, end=30, note="", reason="flip")
LOCATED = dict(keep=True, payoff=14, stages=1, why="flip")
CUT = dict(start=0, end=20, speed=1, layout="fit", zoom=1.25, audio="game", beats=[],
           sfx=None, events="car flips")


@pytest.mark.parametrize("stages,payoff,duration,start,end", [
    (3, 100, 105, 55.9, 100.9),
    (1, 302, 600, 288, 308),
])
def test_cut_can_extend_past_keeper_edges(ctx, monkeypatch, stages, payoff, duration, start, end):
    cfg, video = ctx
    keeper = dict(KEEPER, start=payoff-2, end=payoff+28)
    windows = []
    monkeypatch.setattr(scout, "probe_duration", lambda video: duration)
    monkeypatch.setattr(scout.scan, "contact_sheet",
                        lambda video, lo, hi, *args, **kwargs: windows.append((lo, hi)))
    cut = dict(CUT, start=start, end=end)
    monkeypatch.setattr(scout.llm, "ask", lambda *args: json.dumps(cut))
    assert scout.select_cut(cfg, video, keeper, dict(LOCATED, stages=stages, payoff=payoff), None) == (cut, False)
    assert all(0 <= lo < hi <= duration for lo, hi in windows)


@pytest.mark.parametrize("invalid,success", [(0,True),(1,True),(2,False)])
def test_finish_retries_and_renders(ctx, monkeypatch, invalid, success):
    cfg, video = ctx
    replies = iter([json.dumps(LOCATED)] + ["bad"]*invalid + [json.dumps(CUT)])
    calls = []
    def ask(c,t,p,images,use):
        calls.append(images)
        return next(replies)
    monkeypatch.setattr(scout.llm, "ask", ask)
    monkeypatch.setattr(scout.scan, "contact_sheet", lambda *a, **kw: None)
    monkeypatch.setattr(scout.meme, "run", lambda *a: 20)
    monkeypatch.setattr(scout, "captions", lambda *a, **kw: ["me when", "when i"], raising=False)
    monkeypatch.setattr(scout, "youtube_titles", lambda c, events, lines, use: [None] * len(lines))
    results = scout.finish(cfg, video, KEEPER)
    assert [len(images) for images in calls] == [1,2] + [2]*bool(invalid)
    assert [kind for kind,_ in results] == (["RESULT"]*2 if success else ["SKIPPED"])


@pytest.mark.parametrize("patch", [
    dict(start=-1), dict(end=21), dict(end=0), dict(end=4), dict(start=2),
    dict(speed=3), dict(zoom=2), dict(audio="no"), dict(layout="wide"),
    dict(sfx=dict(at=1,file="../bad.wav")), dict(beats=[dict(at=21,text="OK")]),
    dict(beats=[dict(at=1,text="lowercase")]), dict(beats=[dict(at=1,text="OK")]*3),
])
def test_invalid_cut(patch):
    assert scout.validate_cut(dict(CUT, **patch), 0, 20, False, [0,20], None)


def test_drafts_locate_once_per_keeper(ctx, monkeypatch):
    cfg, video = ctx
    monkeypatch.setattr(scout, "keepers", lambda *a: [KEEPER,dict(KEEPER,peak=40,start=30,end=60,score=61)])
    answers = iter([dict(keep=False,why="no payoff"),dict(LOCATED,payoff=40)])
    monkeypatch.setattr(scout.llm, "ask", lambda *a: json.dumps(next(answers)))
    monkeypatch.setattr(scout.scan, "contact_sheet", lambda *a, **kw: None)
    results = scout.drafts(cfg,video)
    assert results[0] == ("SKIPPED", "15: no payoff") and results[1][0] == "RESULT"
    draft, = cfg["memes_dir"].glob("*.md")
    assert "score: 61\n" in draft.read_text()


def test_caption_judge_and_examples(ctx, monkeypatch):
    cfg, _ = ctx
    (cfg["work_dir"] / "pipeline.db").touch()
    rows = [dict(kind="meme", privacy="public", caption=f"example {i}", kept_3s=i, views=50-i) for i in range(6)]
    monkeypatch.setattr(scout.stats, "report", lambda c: {"rows": rows})
    assert scout.examples(cfg) == [f"example {i}" for i in range(5,0,-1)]
    prompts = []
    replies = iter([["bad"], ["one","two","three","four","five"], {"best": 2,"runner_up":0,"why":"close"}])
    def ask(cfg, task, prompt, images, use):
        assert not images
        prompts.append(prompt)
        return json.dumps(next(replies))
    monkeypatch.setattr(scout.llm, "ask", ask)
    assert scout.captions(cfg, KEEPER, "car flips") == ["three","one"]
    assert "example 5" in prompts[0]
    rows.pop()
    rows.pop()
    assert scout.examples(cfg) == []


def test_bad_captions_cannot_spend_used_retry(ctx, monkeypatch):
    cfg, _ = ctx
    monkeypatch.setattr(scout.llm, "ask", lambda *a: json.dumps(["too long " * 10]*5))
    with pytest.raises(ValueError):
        scout.captions(cfg, KEEPER, "crash", retry=False)


def test_captions_copied_from_the_guide_are_rejected(ctx, monkeypatch):
    cfg, _ = ctx
    prompts = []
    replies = iter([["Ohh noooo, Jason! 😭", "two", "three", "four", "five"], ["one", "two", "three", "four", "five"],
                    {"best": 0, "runner_up": None, "why": "ok"}])
    monkeypatch.setattr(scout.llm, "ask", lambda c, t, prompt, *a: prompts.append(prompt) or json.dumps(next(replies)))
    assert scout.captions(cfg, KEEPER, "car flips") == ["one"]
    assert "is an example from the guides" in prompts[1]


def test_failed_render_can_retry_without_overwriting_review(ctx, monkeypatch):
    cfg, video = ctx
    review = cfg["review_dir"] = cfg["work_dir"] / "review"
    review.mkdir()
    taken = review / (scout.draft_name(video, 15) + ".mp4")
    taken.write_bytes(b"existing")
    monkeypatch.setattr(scout, "locate", lambda *a: LOCATED)
    monkeypatch.setattr(scout, "select_cut", lambda *a: (CUT, False))
    monkeypatch.setattr(scout, "captions", lambda *a, **kw: ["me when"])
    def fail(cfg, path):
        (review / f"{path.stem}.mp4").touch()
        raise OSError("render failed")
    monkeypatch.setattr(meme, "run", fail)
    assert scout.finish(cfg, video, KEEPER)[0][0] == "SKIPPED"
    assert list(review.iterdir()) == [taken] and taken.read_bytes() == b"existing"
    monkeypatch.setattr(meme, "run", lambda *a: 20)
    assert scout.finish(cfg, video, KEEPER)[0][0] == "RESULT"


def test_flag_failure_does_not_lose_other_flags(ctx, monkeypatch):
    cfg, video = ctx
    monkeypatch.setattr(scout, "probe_duration", lambda *a: 100)
    monkeypatch.setattr(scout.flags, "load", lambda *a: [dict(t=t,end=None,note="") for t in (10,80)])
    def resolve(cfg, video, flag, *args):
        if flag["t"] == 10:
            raise SystemExit("missing event")
        return 60,90
    monkeypatch.setattr(scout.flag_window, "resolve", resolve)
    monkeypatch.setattr(scout, "locate", lambda *a: LOCATED)
    rows = scout.drafts(cfg,video,only_flags=True)
    assert [r[0] for r in rows] == ["SKIPPED","RESULT"]


def test_motion_and_multistage_cut(ctx):
    cfg, video = ctx
    import numpy as np
    signal = scout.scan.signals_path(cfg, video)
    signal.parent.mkdir(exist_ok=True)
    np.savez(signal, motion=[0,0,5,5,5,5,5])
    motion = scout.motion_check(cfg, video, 0)
    assert scout.validate_cut(CUT, 0, 20, False, [0,20], *motion)
    cut = dict(CUT, end=45)
    assert scout.validate_cut(cut, 0, 45, False, [0,45], None)
    assert not scout.validate_cut(cut, 0, 45, True, [0,45], None)


def test_two_images_then_caption_judge_share_one_retry(ctx, monkeypatch):
    cfg, video = ctx
    monkeypatch.setattr(scout.scan, "contact_sheet", lambda *a, **kw: None)
    monkeypatch.setattr(scout.trending, "manual_context", lambda: "")
    monkeypatch.setattr(scout.meme, "run", lambda *a: 40)
    opts = dict(CUT, speed=0.5, beats=[dict(at=1.5,text="WAIT FOR IT")],
                sfx=dict(at=6.0,file="vine-boom.mp3"))
    monkeypatch.setattr(scout, "sounds", lambda: ["vine-boom.mp3"])
    choices = ["me when i park","just five more minutes","when rent is due","me after work","my first day"]
    answers = iter([json.dumps(LOCATED), "garbage", "```json\n" + json.dumps(opts) + "\n```",
                    json.dumps(choices), '{"best":0,"runner_up":null,"why":"fits"}',
                    json.dumps([dict(title="Never park here in GTA 6 ⚠️", pattern="curiosity-warning")])])
    sizes = []
    def ask(cfg, task, prompt, images, use):
        sizes.append(len(images))
        return next(answers)
    monkeypatch.setattr(scout.llm, "ask", ask)
    rows = scout.finish(cfg, video, KEEPER)
    assert sizes == [1,2,2,0,0,0] and rows[0][0] == "RESULT"
    draft, = cfg["memes_dir"].glob("*.md")
    assert all(line in draft.read_text() for line in ("youtube_title: Never park here in GTA 6 ⚠️","title_pattern: curiosity-warning","speed: 0.5","1.5 | WAIT FOR IT","6.0 | sfx:vine-boom.mp3"))


def test_first_second_motion_threshold(ctx):
    import numpy as np
    cfg, video = ctx
    assert scout.motion_check(cfg, video, 0) == (None, 0)
    path = scout.scan.signals_path(cfg, video)
    np.savez(path, motion=[0,0,10,20,20,20,20,20])
    assert scout.motion_check(cfg, video, 1.1) == (5,5)
    assert not scout.validate_cut(CUT, 0, 20, False, [0,20], *scout.motion_check(cfg,video,2))
    assert scout.validate_cut(CUT, 0, 20, False, [0,20], *scout.motion_check(cfg,video,0))


def test_flag_owns_matched_window(ctx, monkeypatch):
    cfg, video = ctx
    path = scout.scan.scan_path(cfg,video)
    path.parent.mkdir(exist_ok=True)
    path.touch()
    monkeypatch.setattr(scout.scan,"scan",lambda *a: {"duration":400})
    moment = dict(peak=301,start=281,end=311,clip_score=90,clip_reason="crash")
    monkeypatch.setattr(scout.clip_review,"review",lambda *a: {"moments":[moment]})
    monkeypatch.setattr(scout.flags,"load",lambda *a: [dict(t=300,end=None,note="car")])
    monkeypatch.setattr(scout.flag_window,"resolve",lambda *a: (255,285))
    k, = scout.keepers(cfg,video)
    assert (k["start"],k["end"],k["reason"]) == (255,285,"crash")


def test_caption_rules_missing(ctx, monkeypatch):
    cfg, _ = ctx
    monkeypatch.setattr(scout, "ROOT", cfg["work_dir"])
    (scout.ROOT / "AGENTS.md").write_text("unrelated")
    with pytest.raises(ValueError, match="Captions"):
        scout.captions(cfg,KEEPER,"crash")


@pytest.mark.parametrize("error",[KeyError("rows"), sqlite3.OperationalError("locked")])
def test_stats_errors_disable_examples(ctx, monkeypatch, error):
    cfg, _ = ctx
    (cfg["work_dir"] / "pipeline.db").touch()
    def unavailable(cfg):
        raise error
    monkeypatch.setattr(scout.stats,"report",unavailable)
    assert scout.examples(cfg) == []


def test_unexpected_keeper_failure_continues(ctx,monkeypatch):
    cfg, video = ctx
    monkeypatch.setattr(scout,"keepers",lambda *a: [KEEPER,dict(KEEPER,peak=40)])
    def finish(cfg,video,k,*args,**kwargs):
        if k["peak"] == 15:
            raise RuntimeError("boom")
        return [("RESULT","ok")]
    monkeypatch.setattr(scout,"finish",finish)
    assert scout.run(cfg,video) == [("SKIPPED","15: RuntimeError: boom"),("RESULT","ok")]


def test_judge_says_none_without_retry(ctx,monkeypatch):
    cfg, _ = ctx
    answers = iter([["one","two","three","four","five"], {"best":None,"why":"all too vague"}])
    monkeypatch.setattr(scout.llm,"ask",lambda *a: json.dumps(next(answers)))
    with pytest.raises(ValueError,match="no caption qualified: all too vague"):
        scout.captions(cfg,KEEPER,"crash")


def test_two_keepers_share_caption_examples_and_sounds(ctx,monkeypatch):
    from unittest.mock import Mock
    cfg, video = ctx
    top = Mock(return_value=["example"])
    sounds = Mock(return_value=["boom.wav"])
    monkeypatch.setattr(scout,"examples",top)
    monkeypatch.setattr(scout,"sounds",sounds)
    monkeypatch.setattr(scout,"keepers",lambda *a: [KEEPER,dict(KEEPER,peak=45,start=30,end=60)])
    monkeypatch.setattr(scout.scan,"contact_sheet",lambda *a,**kw: None)
    monkeypatch.setattr(meme,"run",lambda *a: 20)
    replies = []
    for t in (0,30):
        replies.extend([dict(LOCATED,payoff=t+14),dict(CUT,start=t,end=t+20,sfx=dict(at=1,file="boom.wav")),
                        ["one","two","three","four","five"],dict(best=0),
                        [dict(title=f"Jason finds trouble {t} in GTA 6 😭",pattern="character-moment")]])
    answers = iter(replies)
    monkeypatch.setattr(scout.llm,"ask",lambda *a: json.dumps(next(answers)))
    assert [k for k,_ in scout.run(cfg,video)] == ["RESULT","RESULT"]
    top.assert_called_once_with(cfg)
    sounds.assert_called_once_with()
