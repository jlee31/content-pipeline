import json
import sqlite3
import sys

import pytest

from storypipe import cli, config, db, handpost, publication, snapshots

CFG = config.load()


def review(tmp_path, item_id="vid"):
    d = tmp_path / "review"
    d.mkdir(exist_ok=True)
    (d / f"{item_id}.mp4").write_bytes(b"\0" * 10)
    (d / f"{item_id}.txt").write_text("Title\n")
    (d / f"{item_id}.jpg").write_bytes(b"jpg")
    work = tmp_path / "work"
    work.mkdir(exist_ok=True)
    return {**CFG, "review_dir": d, "work_dir": work, "posted_file": tmp_path / "posted.txt",
            "publish": {**(CFG.get("publish") or {}), "intended": ["youtube", "tiktok", "instagram"]}}


def test_hand_post_requires_platform_and_url_or_remote_id(tmp_path):
    cfg = review(tmp_path)
    with pytest.raises(SystemExit, match="platform"):
        handpost.record(cfg, "vid", platform="", url="https://youtu.be/abc123")
    with pytest.raises(SystemExit, match="URL or remote id"):
        handpost.record(cfg, "vid", platform="youtube", url="", remote_id="")


def test_hand_post_records_through_publication_and_keeps_review(tmp_path):
    cfg = review(tmp_path)
    result = handpost.record(cfg, "vid", platform="youtube", url="https://youtu.be/abc123XYZ",
                             at="2026-12-24T15:00:00+00:00", by="alex")
    assert result["id"] == "abc123XYZ"
    assert result["method"] == "hand"
    assert result["posted_by"] == "alex"
    assert result["at"] == "2026-12-24T15:00:00+00:00"
    log = json.loads((cfg["work_dir"] / "published.json").read_text())
    assert log["vid"]["youtube"]["url"] == "https://youtu.be/abc123XYZ"
    assert log["vid"]["youtube"]["method"] == "hand"
    (up,) = db.uploads(cfg, "vid")
    assert up["remote_id"] == "abc123XYZ" and up["platform"] == "youtube"
    assert (cfg["review_dir"] / "vid.mp4").exists()
    assert not cfg["posted_file"].exists()
    tracking = json.loads((cfg["work_dir"] / "post-tracking.json").read_text())
    assert tracking["items"]["vid"]["recorded"] == ["youtube"]
    assert tracking["items"]["vid"]["missing"] == ["tiktok", "instagram"]


def test_hand_post_accepts_remote_id_without_url(tmp_path):
    cfg = review(tmp_path)
    result = handpost.record(cfg, "vid", platform="tiktok", remote_id="7123", by="sam")
    assert result["id"] == "7123"
    assert "tiktok" in result["url"]


def test_cleanup_only_after_every_intended_platform(tmp_path):
    cfg = review(tmp_path)
    handpost.record(cfg, "vid", platform="youtube", url="https://youtu.be/aaa111")
    handpost.record(cfg, "vid", platform="tiktok", remote_id="t1")
    assert (cfg["review_dir"] / "vid.mp4").exists()
    handpost.record(cfg, "vid", platform="instagram", url="https://www.instagram.com/reel/ig1/")
    assert not (cfg["review_dir"] / "vid.mp4").exists()
    assert "vid" in cfg["posted_file"].read_text()
    tracking = json.loads((cfg["work_dir"] / "post-tracking.json").read_text())
    assert tracking["items"]["vid"]["missing"] == []
    assert tracking["items"]["vid"]["details_missing"] is False


def test_mark_posted_without_details_keeps_files_and_flags_todo(tmp_path):
    cfg = review(tmp_path)
    flagged = handpost.flag_missing(cfg, ["vid"])
    assert flagged == ["vid"]
    assert (cfg["review_dir"] / "vid.mp4").exists()
    assert not cfg["posted_file"].exists()
    tracking = json.loads((cfg["work_dir"] / "post-tracking.json").read_text())
    assert tracking["items"]["vid"]["details_missing"] is True
    assert "vid" in tracking["todo"]


def test_cli_posted_without_platform_flags_missing(tmp_path, monkeypatch, capsys):
    cfg = review(tmp_path)
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(sys, "argv", ["storypipe", "posted", "vid"])
    cli.main()
    out = capsys.readouterr().out
    assert "details missing" in out
    assert (cfg["review_dir"] / "vid.mp4").exists()
    assert not cfg["posted_file"].exists()


def test_cli_posted_hand_log(tmp_path, monkeypatch, capsys):
    cfg = review(tmp_path)
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(sys, "argv", [
        "storypipe", "posted", "vid", "--platform", "youtube",
        "--url", "https://youtu.be/cliVid01", "--by", "alex",
        "--at", "2026-12-24T16:00:00Z",
    ])
    cli.main()
    out = capsys.readouterr().out
    assert "youtube" in out and "cliVid01" in out
    log = json.loads((cfg["work_dir"] / "published.json").read_text())
    assert log["vid"]["youtube"]["posted_by"] == "alex"
    assert (cfg["review_dir"] / "vid.mp4").exists()


def test_consistency_check_reports_store_mismatches(tmp_path):
    cfg = review(tmp_path)
    db.record_upload(cfg, "ig-only", "instagram", {"id": "ig1", "url": "https://instagram.com/reel/ig1"})
    db.record_upload(cfg, "tt-only", "tiktok", {"publish_id": "t1"})
    config.write_json(cfg["work_dir"] / "published.json", {
        "yt-log": {"youtube": {"id": "yt1", "url": "https://youtu.be/yt1"}},
    })
    cfg["posted_file"].write_text("posted-bare\n")
    report = handpost.check(cfg)
    text = "\n".join(report["mismatches"])
    assert report["empty"] is False
    assert "ig-only" in text and "instagram" in text
    assert "tt-only" in text and "tiktok" in text
    assert "yt-log" in text
    assert "posted-bare" in text


def test_consistency_check_says_when_local_db_is_empty(tmp_path):
    cfg = review(tmp_path)
    (cfg["review_dir"] / "vid.mp4").unlink()
    report = handpost.check(cfg)
    assert report["empty"] is True
    assert "empty" in report["summary"].lower()


def test_cli_posted_check_prints_empty_db(tmp_path, monkeypatch, capsys):
    cfg = review(tmp_path)
    (cfg["review_dir"] / "vid.mp4").unlink()
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(sys, "argv", ["storypipe", "posted-check"])
    cli.main()
    assert "empty" in capsys.readouterr().out.lower()


def test_publication_record_still_writes_api_uploads(tmp_path):
    cfg = review(tmp_path)
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "vid", "youtube", {"id": "api1", "url": "https://youtu.be/api1", "method": "api"})
    (up,) = db.uploads(cfg, "vid")
    assert up["remote_id"] == "api1"


def test_hand_post_writes_a_publish_snapshot_with_the_public_time(tmp_path):
    cfg = review(tmp_path)
    handpost.record(cfg, "vid", "youtube", url="https://youtu.be/snap123", at="2026-12-24T10:00:00-05:00", by="alex")
    (row,) = snapshots.list_snapshots(cfg, "vid")
    assert (row["method"], row["posted_by"], row["remote_id"]) == ("hand", "alex", "snap123")
    assert row["public_at"] == "2026-12-24T15:00:00+00:00"
    assert row["backfilled"] == 0


def test_hand_post_after_a_private_api_upload_records_when_it_went_public(tmp_path):
    cfg = review(tmp_path)
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "vid", "tiktok", {"publish_id": "p1", "privacy": "SELF_ONLY"})
    assert db.uploads(cfg, "vid")[0]["public_at"] is None
    assert snapshots.list_snapshots(cfg, "vid")[0]["public_at"] is None
    handpost.record(cfg, "vid", "tiktok", url="https://www.tiktok.com/@a/video/7123", at="2026-12-24T15:00:00Z")
    assert db.uploads(cfg, "vid")[0]["public_at"] == "2026-12-24T15:00:00+00:00"
    assert snapshots.list_snapshots(cfg, "vid")[-1]["public_at"] == "2026-12-24T15:00:00+00:00"


def test_hand_post_rejects_a_time_it_cannot_read(tmp_path):
    cfg = review(tmp_path)
    with pytest.raises(SystemExit, match="ISO 8601"):
        handpost.record(cfg, "vid", "youtube", url="https://youtu.be/abc123", at="yesterday")
    assert db.uploads(cfg, "vid") == []


def test_flagging_freezes_the_creative_before_later_edits(tmp_path):
    cfg = {**review(tmp_path), "memes_dir": tmp_path / "memes"}
    cfg["memes_dir"].mkdir()
    draft = "clip: content/gta/recordings/a.mkv\nstart: 1\nend: 9\ncaption: {}\n---\n"
    (cfg["memes_dir"] / "vid.md").write_text(draft.format("AS POSTED"))
    handpost.flag_missing(cfg, ["vid"])
    (cfg["memes_dir"] / "vid.md").write_text(draft.format("EDITED LATER"))
    handpost.record(cfg, "vid", "youtube", url="https://youtu.be/abc123")
    assert snapshots.list_snapshots(cfg, "vid")[0]["caption"] == "AS POSTED"


def test_reconcile_keeps_hand_post_details(tmp_path):
    cfg = review(tmp_path)
    handpost.record(cfg, "vid", "youtube", url="https://youtu.be/abc123", at="2026-12-24T15:00:00Z", by="alex")
    with db.connect(cfg) as con:
        con.execute("UPDATE uploads SET url='stale', method=NULL, posted_by=NULL, public_at=NULL")
    db.import_existing(cfg)
    (row,) = db.uploads(cfg, "vid")
    assert (row["method"], row["posted_by"], row["public_at"]) == ("hand", "alex", "2026-12-24T15:00:00+00:00")
    assert not any("reconciled" in n for n in db.import_existing(cfg))


def test_recording_the_same_post_again_keeps_who_and_when(tmp_path):
    cfg = review(tmp_path)
    handpost.record(cfg, "vid", "youtube", url="https://youtu.be/abc123", at="2026-12-24T15:00:00Z", by="alex")
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "vid", "youtube", {"id": "abc123", "url": "https://youtu.be/abc123"})
    (row,) = db.uploads(cfg, "vid")
    assert (row["posted_by"], row["public_at"]) == ("alex", "2026-12-24T15:00:00+00:00")


def test_database_from_main_at_version_2_gets_the_hand_post_columns(tmp_path):
    cfg = review(tmp_path)
    with sqlite3.connect(cfg["work_dir"] / "pipeline.db") as con:  # what main created before this branch
        con.executescript(db.SCHEMA.replace("    method TEXT, posted_by TEXT, public_at TEXT,\n", ""))
        con.execute("ALTER TABLE uploads ADD COLUMN publish_at TEXT")
        for statement in db.SCHEMA_V2:
            con.execute(statement)
        con.execute("PRAGMA user_version = 2")
    handpost.record(cfg, "vid", "youtube", url="https://youtu.be/abc123", by="alex")
    assert db.uploads(cfg, "vid")[0]["posted_by"] == "alex"
