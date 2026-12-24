import json
import sqlite3
import sys

import pytest

from storypipe import cli, config, db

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


def test_stats_schema_migrates_calendar_day_rows(cfg):
    path = cfg["work_dir"] / "pipeline.db"
    with sqlite3.connect(path) as con:
        con.execute("""CREATE TABLE stats (
            item_id TEXT NOT NULL, day TEXT NOT NULL, views INTEGER, avg_view_seconds REAL, avg_view_pct REAL,
            likes INTEGER, PRIMARY KEY (item_id, day))""")
        con.execute("INSERT INTO stats VALUES ('clip', '2026-12-01', 9, NULL, NULL, 1)")
        con.execute("PRAGMA user_version = 1")
    with db.connect(cfg) as con:
        rows = {(r["platform"], r["snapshot"]): r["views"] for r in con.execute("SELECT * FROM stats")}
        pk = [row["name"] for row in con.execute("PRAGMA table_info(stats)") if row["pk"]]
    assert pk == ["item_id", "platform", "snapshot"]
    assert rows[("youtube", "2026-12-01")] == 9
    assert rows[("youtube", "latest")] == 9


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


def test_batch_startup_reports_and_reconciles_file_state(cfg, monkeypatch, capsys, tmp_path):
    cfg["scripts_dir"] = tmp_path / "scripts"
    db.set_status(cfg, "missing", "rendered")
    db.set_status(cfg, "stale", "draft")
    db.set_status(cfg, "db-only-post", "posted")
    db.record_upload(cfg, "db-only-upload", "youtube", {"id": "old"})
    (cfg["posted_file"]).write_text("file-only-post\n")
    for item_id in ("new", "stale"):
        (cfg["review_dir"] / f"{item_id}.mp4").touch()
    config.write_json(cfg["work_dir"] / "published.json",
                      {"file-only-upload": {"youtube": {"id": "remote"}}})
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(sys, "argv", ["storypipe", "batch"])

    cli.main()

    output = capsys.readouterr()
    assert "missing.mp4" in output.err
    assert "db-only-post" in output.err
    assert "db-only-upload" in output.err
    assert "new" in output.err and "stale" in output.err
    assert {row["id"] for row in db.items(cfg, "rendered")} == {"missing", "new", "stale"}
    assert {row["id"] for row in db.items(cfg, "posted")} == {"db-only-post", "file-only-post"}
    assert db.uploads(cfg, "file-only-upload")[0]["remote_id"] == "remote"

    cli.main()

    warnings = capsys.readouterr().err
    assert "missing.mp4" in warnings
    assert "stale" not in warnings and "file-only-upload" not in warnings


def test_clean_startup_works_while_another_job_holds_write_reservation(cfg):
    db.upsert_item(cfg, "draft")
    with sqlite3.connect(cfg["work_dir"] / "pipeline.db") as writer:
        writer.execute("BEGIN IMMEDIATE")
        assert db.import_existing(cfg) == []


def test_import_knows_a_clip_by_its_render_folder(cfg):
    """Its draft is gone; 'story' here would let `schedule` upload the clip to the stories channel."""
    (cfg["review_dir"] / "clip.mp4").write_bytes(b"x")
    (cfg["work_dir"] / "memes" / "clip").mkdir(parents=True)
    db.import_existing(cfg)
    assert {r["id"]: r["kind"] for r in db.items(cfg)}["clip"] == "meme"
