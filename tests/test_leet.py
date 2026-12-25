import json
import subprocess

from storypipe import leet


def test_slugify_strips_problem_number():
    assert leet.slugify("853. Car Fleet") == "car-fleet"
    assert leet.slugify("LeetCode 647: Palindromic Substrings\nGiven a string s...") == "palindromic-substrings"
    assert leet.slugify("Two Sum") == "two-sum"


def test_request_new_then_more_notes(tmp_path):
    req = leet.write_request(tmp_path, "Two Sum", "mention the hash map trick", revise=False)
    assert req.read_text() == "# Two Sum\n\n## Notes\n\nmention the hash map trick\n"
    leet.write_request(tmp_path, "two-sum", "use a female voice", revise=True)
    text = req.read_text()
    assert text.startswith("# Two Sum\n") and "## More notes (" in text and text.endswith("use a female voice\n")


def test_parse_result():
    log = "blah\nNOTE: hash map trick -> insight beat\nRESULT: content/leetcode/two-sum/output/TwoSum.mp4 121.4s\n"
    assert leet.parse_result(log) == {"video": "content/leetcode/two-sum/output/TwoSum.mp4", "seconds": 121.4,
                                      "notes": ["hash map trick -> insight beat"]}
    assert leet.parse_result("FAILED: render crashed\n")["error"] == "render crashed"


def other_video_folder(tmp_path, monkeypatch):
    """A pretend content/leetcode/ dir holding one other video, so the test doesn't rely on local folders."""
    anim = tmp_path / "animations"
    (anim / "carfleet").mkdir(parents=True)
    monkeypatch.setattr(leet, "ANIM", anim)


def test_agent_is_fenced_in(tmp_path, monkeypatch):
    other_video_folder(tmp_path, monkeypatch)
    cmd, _, cli = leet.command({}, "two-sum", revise=False)
    assert cli == "claude"
    denied = cmd[cmd.index("--disallowedTools") + 1:]
    for path in ("content/leetcode/common/**", "content/leetcode/GUIDE.md", "storypipe/**", "content/reddit/stories/**", "config.yaml"):
        assert f"Edit({path})" in denied
    assert "Edit(content/leetcode/carfleet/**)" in denied  # other videos are off limits
    assert "Edit(content/leetcode/two-sum/**)" not in denied
    assert not any("storypipe upload" in a or "storypipe posted" in a for a in leet.ALLOWED)


def test_run_writes_result_and_clears_marker(tmp_path, monkeypatch):
    monkeypatch.setattr(leet, "ANIM", tmp_path)
    monkeypatch.setattr(leet, "ROOT", tmp_path)
    seen = {}

    def fake_run(cmd, cwd, stdout, **kw):
        seen["building"] = (tmp_path / "two-sum" / ".building").exists()
        stdout.write("RESULT: content/leetcode/two-sum/output/TwoSum.mp4 100s\n")
        return subprocess.CompletedProcess(cmd, 0)

    monkeypatch.setattr(leet.subprocess, "run", fake_run)
    staged = []
    monkeypatch.setattr(leet, "stage", lambda cfg, slug: staged.append(slug))
    cfg = {"work_dir": tmp_path / "work"}
    res = leet.run(cfg, "1. Two Sum", "show duplicates")
    assert seen["building"] and not (tmp_path / "two-sum" / ".building").exists()
    assert json.loads((tmp_path / "two-sum" / "result.json").read_text())["seconds"] == 100
    assert res["video"].endswith("TwoSum.mp4")
    assert staged == ["two-sum"]  # a successful run is staged for upload


def test_stage_copies_video_thumb_and_caption(tmp_path, monkeypatch):
    monkeypatch.setattr(leet, "ANIM", tmp_path / "animations")
    monkeypatch.setattr(leet, "ROOT", tmp_path)
    folder = tmp_path / "animations" / "two-sum"
    (folder / "output").mkdir(parents=True)
    (folder / "request.md").write_text("# 1. Two Sum\n")
    (folder / "narration.py").write_text("THUMBNAIL_AT = 50\nLINES = []\n")
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "color=c=gray:s=320x180:d=3", "-r", "10",
                    str(folder / "output" / "TwoSum.mp4")], check=True)
    cfg = {"review_dir": tmp_path / "review", "work_dir": tmp_path / "work", "posted_file": tmp_path / "posted.txt"}

    assert leet.stage(cfg, "two-sum") == "leet-two-sum"
    for ext in (".mp4", ".jpg", ".txt"):
        assert (tmp_path / "review" / f"leet-two-sum{ext}").exists()
    text = (tmp_path / "review" / "leet-two-sum.txt").read_text()
    assert text.startswith("Two Sum Explained Visually | LeetCode\n\n#leetcode")  # fallback caption

    (folder / "caption.txt").write_text("Two Sum in 2 minutes\n\n#leetcode #hashmap\n\nOne pass.\n")
    leet.stage(cfg, "two-sum")
    assert (tmp_path / "review" / "leet-two-sum.txt").read_text().startswith("Two Sum in 2 minutes")

    (tmp_path / "posted.txt").write_text("leet-two-sum\n")
    assert leet.stage(cfg, "two-sum") is None  # posted ones aren't staged again


def test_leet_uploads_are_not_shorts(tmp_path):
    from storypipe import publish
    (tmp_path / "leet-two-sum.txt").write_text("Two Sum Explained\n\n#leetcode #hashmap\n\nOne pass.\n")
    (tmp_path / "story.txt").write_text("AITA for x\n\n#reddit\n")
    cfg = {"review_dir": tmp_path}
    assert publish.metadata(cfg, "leet-two-sum")["title"] == "Two Sum Explained"
    assert publish.metadata(cfg, "story")["title"].endswith("#Shorts")


def test_codex_leet_command_gets_the_fences_as_prompt_text(tmp_path, monkeypatch):
    other_video_folder(tmp_path, monkeypatch)
    cmd, _, cli = leet.command({"agents": {"provider": "codex"}}, "two-sum", revise=False)
    assert cli == "codex" and cmd[:2] == ["codex", "exec"]
    for path in ("content/leetcode/common/**", "storypipe/**", "content/leetcode/carfleet/**"):
        assert f"Do not create or modify: {path}" in cmd[-1]
    assert "Do not create or modify: content/leetcode/two-sum/**" not in cmd[-1]
