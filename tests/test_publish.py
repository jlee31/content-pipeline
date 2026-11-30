import json

from storypipe import config, publish

CFG = config.load()


def review(tmp_path, item_id, txt):
    d = tmp_path / "review"
    d.mkdir(exist_ok=True)
    (d / f"{item_id}.txt").write_text(txt)
    (d / f"{item_id}.mp4").write_bytes(b"\0" * 10)
    return {**CFG, "review_dir": d, "work_dir": tmp_path / "work", "posted_file": tmp_path / "posted.txt"}


def test_metadata_from_review_caption(tmp_path):
    cfg = review(tmp_path, "vid", "AITAH for divorcing my wife?\n\n#reddit #redditstories #aitah\n\nMusic: Lofi Study\n")
    m = publish.metadata(cfg, "vid")
    assert m["title"] == "AITAH for divorcing my wife? #Shorts"
    assert m["tags"] == ["reddit", "redditstories", "aitah"]
    assert m["description"].startswith("AITAH for divorcing my wife?\n\n#reddit #redditstories #aitah\n\nMusic: Lofi Study")
    assert m["caption"] == "AITAH for divorcing my wife? #reddit #redditstories #aitah"


def test_long_title_is_cut_to_youtube_limit(tmp_path):
    cfg = review(tmp_path, "vid", ("word " * 40).strip() + "\n\n#reddit\n")
    m = publish.metadata(cfg, "vid")
    assert len(m["title"]) <= 100 and m["title"].endswith("#Shorts")


def test_code_from_redirect_url():
    assert publish.code_from("https://example.com/cb?code=abc123&scopes=x&state=1") == "abc123"
    assert publish.code_from("  abc123 ") == "abc123"


def test_run_records_results_and_marks_posted(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "Title\n\n#reddit\n")
    cfg["work_dir"].mkdir()
    monkeypatch.setattr(publish, "upload_youtube", lambda c, i, at=None: {"id": "y1", "url": "https://youtu.be/y1"})
    monkeypatch.setattr(publish, "upload_tiktok", lambda c, i: {"publish_id": "t1", "status": "SEND_TO_USER_INBOX"})

    out = publish.run(cfg, ["vid", "missing"])
    log = json.loads((cfg["work_dir"] / "published.json").read_text())
    assert log["vid"]["youtube"]["url"] == "https://youtu.be/y1"
    assert log["vid"]["tiktok"]["status"] == "SEND_TO_USER_INBOX"
    assert "vid" in cfg["posted_file"].read_text()
    assert not (cfg["review_dir"] / "vid.mp4").exists()
    assert any("MISSING" in line and "missing" in line for line in out)


def test_run_keeps_review_when_a_platform_fails(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "Title\n\n#reddit\n")
    cfg["work_dir"].mkdir()
    monkeypatch.setattr(publish, "upload_youtube", lambda c, i, at=None: {"id": "y1", "url": "https://youtu.be/y1"})

    def boom(c, i):
        raise SystemExit("TikTok: no token")
    monkeypatch.setattr(publish, "upload_tiktok", boom)

    publish.run(cfg, ["vid"])
    assert (cfg["review_dir"] / "vid.mp4").exists()
    assert not cfg["posted_file"].exists()
    # a retry skips YouTube (already done) and only needs TikTok
    monkeypatch.setattr(publish, "upload_tiktok", lambda c, i: {"publish_id": "t1", "status": "PUBLISH_COMPLETE"})
    publish.run(cfg, ["vid"])
    assert "vid" in cfg["posted_file"].read_text()


def test_separate_posts_keep_review_until_both_platforms_succeed(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "Title\n")
    cfg["work_dir"].mkdir()
    calls = []

    def youtube(cfg, item_id, publish_at=None):
        calls.append("youtube")
        return {"id": "y1"}

    def tiktok(cfg, item_id):
        calls.append("tiktok")
        return {"publish_id": "t1"}

    monkeypatch.setattr(publish, "upload_youtube", youtube)
    monkeypatch.setattr(publish, "upload_tiktok", tiktok)

    publish.run(cfg, ["vid"], yt=False, keep_review_until_both=True)
    publish.run(cfg, ["vid"], yt=False, keep_review_until_both=True)
    assert calls == ["tiktok"]
    assert (cfg["review_dir"] / "vid.mp4").exists()
    assert not cfg["posted_file"].exists()

    publish.run(cfg, ["vid"], tt=False, keep_review_until_both=True)
    assert calls == ["tiktok", "youtube"]
    assert not (cfg["review_dir"] / "vid.mp4").exists()
    assert "vid" in cfg["posted_file"].read_text()
