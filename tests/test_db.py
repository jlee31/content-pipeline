import json

import pytest

from storypipe import config, db

CFG = config.load()


@pytest.fixture
def cfg(tmp_path):
    (tmp_path / "review").mkdir()
    (tmp_path / "work").mkdir()
    return {**CFG, "review_dir": tmp_path / "review", "work_dir": tmp_path / "work",
            "posted_file": tmp_path / "posted.txt"}


def test_upsert_and_status_filter(cfg):
    db.upsert_item(cfg, "a", kind="story")
    db.upsert_item(cfg, "b", kind="meme")
    db.set_status(cfg, "b", "rendered")
    assert [i["id"] for i in db.items(cfg, status="rendered")] == ["b"]
    assert {i["id"] for i in db.items(cfg)} == {"a", "b"}


def test_upsert_keeps_existing_status(cfg):
    db.upsert_item(cfg, "a", kind="story")
    db.set_status(cfg, "a", "approved")
    db.upsert_item(cfg, "a", kind="story")
    assert db.items(cfg, status="approved")[0]["id"] == "a"


def test_invalid_status_rejected(cfg):
    db.upsert_item(cfg, "a", kind="story")
    with pytest.raises(ValueError):
        db.set_status(cfg, "a", "bogus")


def test_set_status_creates_missing_item(cfg):
    db.set_status(cfg, "new", "rendered")
    assert db.items(cfg)[0]["id"] == "new"


def test_record_upload(cfg):
    db.record_upload(cfg, "a", "youtube", {"id": "y1", "url": "https://youtu.be/y1", "privacy": "private"})
    (up,) = db.uploads(cfg, "a")
    assert up["platform"] == "youtube" and up["url"] == "https://youtu.be/y1" and up["remote_id"] == "y1"


def test_import_existing_files(cfg):
    (cfg["posted_file"]).write_text("old1\nold2\n")
    (cfg["review_dir"] / "vid.mp4").write_bytes(b"x")
    (cfg["review_dir"] / "vid.txt").write_text("t")  # not a video: ignored
    (cfg["work_dir"] / "published.json").write_text(json.dumps(
        {"old1": {"youtube": {"id": "y1", "url": "u", "privacy": "private", "at": "2026-11-16T00:00:00+00:00"}}}))
    db.import_existing(cfg)
    by_id = {i["id"]: i["status"] for i in db.items(cfg)}
    assert by_id == {"old1": "posted", "old2": "posted", "vid": "rendered"}
    assert db.uploads(cfg, "old1")[0]["remote_id"] == "y1"
    db.import_existing(cfg)  # idempotent
    assert len(db.items(cfg)) == 3 and len(db.uploads(cfg, "old1")) == 1


def test_import_does_not_downgrade_status(cfg):
    (cfg["review_dir"] / "vid.mp4").write_bytes(b"x")
    db.set_status(cfg, "vid", "approved")
    db.import_existing(cfg)
    assert db.items(cfg, status="approved")[0]["id"] == "vid"


def test_mark_posted_updates_db(cfg):
    (cfg["review_dir"] / "vid.mp4").write_bytes(b"x")
    db.set_status(cfg, "vid", "rendered")
    config.mark_posted(cfg, ["vid"])
    assert db.items(cfg, status="posted")[0]["id"] == "vid"


def test_status_report_counts_and_queue(cfg):
    db.set_status(cfg, "a", "rendered")
    db.set_status(cfg, "b", "rendered")
    db.set_status(cfg, "c", "posted")
    out = db.report(cfg)
    assert "rendered 2" in out and "posted 1" in out
    assert "a" in out and "b" in out
