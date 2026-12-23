from storypipe import agent, config, fetch
import pytest

CFG = config.load()


def test_save_clip_scores_requires_all_candidates_and_preserves_signals(tmp_path):
    path = tmp_path / "scan.json"
    original = {"moments": [{"peak": 4, "score": 9.0}, {"peak": 20, "score": 2.0}]}
    config.write_json(path, original)
    with pytest.raises(SystemExit, match="1 of 2"):
        agent.save_clip_scores(path, "CLIP_SCORE: 4 8 Map transition.\nCLIP_SCORE: 20 101 Out of range.")
    assert config.read_json(path) == original
    agent.save_clip_scores(path, "CLIP_SCORE: 4 8 Map transition.\nCLIP_SCORE: 20 84 Car flips over a barrier.")
    assert config.read_json(path)["moments"] == [
        {"peak": 4, "score": 9.0, "clip_score": 8, "clip_reason": "Map transition."},
        {"peak": 20, "score": 2.0, "clip_score": 84, "clip_reason": "Car flips over a barrier."},
    ]


def post(**kw):
    base = {"id": "abc", "title": "AITA for refusing to pay my sister's $3,000 wedding bill?", "subreddit": "AITAH",
            "permalink": "/r/AITAH/comments/abc/x/", "score": 800, "num_comments": 400, "over_18": False,
            "stickied": False, "selftext": " ".join(["I told her no and she screamed at me."] * 60)}
    return {**base, **kw}


def test_score_prefers_conflict_with_stakes_over_bland():
    bland = post(title="Nice day at the park", selftext=" ".join(["We walked around and it was pleasant."] * 60),
                 score=800, num_comments=20)
    assert fetch.score(post()) > fetch.score(bland) + 2


def test_usable_filters():
    fc = fetch.settings(CFG)
    assert fetch.usable(post(), fc)
    assert not fetch.usable(post(over_18=True), fc)
    assert not fetch.usable(post(selftext="[removed]"), fc)
    assert not fetch.usable(post(selftext="too short"), fc)


def test_run_writes_stories_and_remembers_them(tmp_path, monkeypatch):
    cfg = {**CFG, "stories_dir": tmp_path / "stories", "work_dir": tmp_path / "work",
           "fetch": {"subreddits": ["AITAH"], "picks": 2}}
    posts = [post(id="a", score=100), post(id="b", score=900, title="My husband hid $40k. AITA?"), post(id="c", score=50)]
    monkeypatch.setattr(fetch, "listing", lambda sub, t, limit: posts)

    written = fetch.run(cfg)
    assert [p.name[-5:] for p in written] == ["01.md", "02.md"]
    first = written[0].read_text().splitlines()
    assert first[0].startswith("My husband hid $40k")  # highest score first, title on line 1
    assert len(first) >= 2

    # second run skips what was picked and keeps numbering going, past the highest number even after a delete
    written[0].unlink()
    written2 = fetch.run(cfg)
    assert [p.name[-5:] for p in written2] == ["03.md"] and written[1].exists()
    seen = config.read_json(cfg["work_dir"] / "seen.json")
    assert set(seen) == {"a", "b", "c"}


def test_pending_matches_desk_rule(tmp_path):
    cfg = {**CFG, "stories_dir": tmp_path / "stories", "scripts_dir": tmp_path / "scripts",
           "work_dir": tmp_path / "work"}
    for d in ("stories", "scripts"):
        (tmp_path / d).mkdir()
    for name in ("1111-01.md", "1111-02.md", "1111-03.md"):
        (tmp_path / "stories" / name).write_text("t\nbody\n")
    (tmp_path / "scripts" / "1111-01.md").write_text("title: x\n---\nbody")
    (tmp_path / "scripts" / "1111-02-p1.md").write_text("title: x\n---\nbody")
    assert [s.name for s in agent.pending(cfg)] == ["1111-03.md"]


def test_score_for_matches_by_file_name(tmp_path):
    cfg = {**CFG, "work_dir": tmp_path / "work"}
    cfg["work_dir"].mkdir()
    config.write_json(cfg["work_dir"] / "seen.json", {
        "a": {"file": "1111-01.md", "score": 7.5},
        "b": {"file": "1111-02.md", "score": 2.0},
    })
    assert fetch.score_for(cfg, "1111-01") == 7.5
    assert fetch.score_for(cfg, "1111-02") == 2.0


def test_score_for_none_when_no_seen_entry(tmp_path):
    cfg = {**CFG, "work_dir": tmp_path / "work"}
    cfg["work_dir"].mkdir()
    config.write_json(cfg["work_dir"] / "seen.json", {"a": {"file": "1111-01.md", "score": 7.5}})
    assert fetch.score_for(cfg, "1111-99") is None


def test_score_for_none_when_no_seen_file_at_all(tmp_path):
    cfg = {**CFG, "work_dir": tmp_path / "work"}
    assert fetch.score_for(cfg, "1111-01") is None


def test_pending_excludes_low_score_but_keeps_unscored_and_high_score(tmp_path):
    cfg = {**CFG, "stories_dir": tmp_path / "stories", "scripts_dir": tmp_path / "scripts",
           "work_dir": tmp_path / "work", "auto": {"min_score": 5.0}}
    (tmp_path / "stories").mkdir()
    (tmp_path / "scripts").mkdir()
    (tmp_path / "work").mkdir()
    for name in ("1111-01", "1111-02", "1111-03"):  # low, high, unscored
        (tmp_path / "stories" / f"{name}.md").write_text("t\nbody\n")
    config.write_json(tmp_path / "work" / "seen.json", {
        "a": {"file": "1111-01.md", "score": 2.0},
        "b": {"file": "1111-02.md", "score": 8.0},
    })
    assert [s.name for s in agent.pending(cfg)] == ["1111-02.md", "1111-03.md"]


def test_parse_results():
    text = "blah\nRESULT: my-story 58.3s\nSKIPPED: graphic\nnot a result"
    assert agent.parse_results(text) == [("RESULT", "my-story 58.3s"), ("SKIPPED", "graphic")]


def test_drive_windows_finds_steady_motion_and_skips_menus():
    import numpy as np
    from storypipe import scan
    rng = np.random.default_rng(0)
    motion = rng.uniform(1, 3, 600)          # walking-ish
    motion[100:200] = rng.uniform(8, 10, 100)  # fast steady driving
    motion[300:420] = rng.uniform(6, 7, 120)   # slower driving
    dead = np.zeros(600, bool)
    dead[330:345] = True                       # pause menu inside the slower stretch
    wins = scan.drive_windows(motion, dead, 60, 3)
    assert wins and 100 <= wins[0]["start"] <= 140
    assert all(not (w["start"] < 345 and w["end"] > 330) for w in wins)


def test_agent_cannot_publish_or_mark_posted():
    from storypipe import agent
    bash = [a for a in agent.ALLOWED if a.startswith("Bash(.venv/bin/python")]
    assert bash and all("storypipe:*" not in a for a in bash), "no blanket storypipe permission"
    for cmd in ("make", "batch", "meme", "memes", "peek"):
        assert f"Bash(.venv/bin/python -m storypipe {cmd}:*)" in bash
    for cmd in ("upload", "posted", "tiktok-auth"):
        assert f"Bash(.venv/bin/python -m storypipe {cmd}:*)" in agent.DENIED
    assert "Bash(rm output/review/*..*)" in agent.DENIED  # no path traversal out of review/


def test_clip_scores_and_results_tolerate_markdown_bullets(tmp_path):
    path = tmp_path / "scan.json"
    config.write_json(path, {"moments": [{"peak": 4}]})
    agent.save_clip_scores(path, "- `CLIP_SCORE: 4 70 Ragdoll off a bridge.`\n")
    assert config.read_json(path)["moments"][0]["clip_score"] == 70
    assert agent.parse_results("- RESULT: crash 12.0s\n* `SKIPPED: menu`") == [("RESULT", "crash 12.0s"), ("SKIPPED", "menu")]


def test_agent_prompts_and_fences_use_the_configured_layout():
    from storypipe import leet
    rel = lambda p: p.relative_to(config.ROOT).as_posix()
    stories, scripts, review = rel(CFG["stories_dir"]), rel(CFG["scripts_dir"]), rel(CFG["review_dir"])
    assert f"Edit({stories}/**)" in agent.DENIED and f"Edit({stories}/**)" in leet.DENIED
    assert f"Bash(rm {review}/:*)" in agent.ALLOWED
    assert f"{stories}/{{name}}" in agent.PROMPT and f"{scripts}/{{stem}}.md" in agent.PROMPT
    prompt = agent.MEMES_PROMPT.format(video="r.mov", source="", memes_dir=rel(CFG["memes_dir"]))
    assert f"{rel(CFG['memes_dir'])}/<short-name>.md" in prompt
