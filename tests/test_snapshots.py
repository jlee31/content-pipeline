"""Immutable publish-time creative metadata (issue #37)."""
import json
import sqlite3
from pathlib import Path

import pytest

from storypipe import cli, config, db, publication, snapshots, stats
from storypipe.config import ROOT


def setup(tmp_path):
    cfg = {**config.load(), "work_dir": tmp_path / "work", "scripts_dir": tmp_path / "scripts",
           "review_dir": tmp_path / "review", "memes_dir": tmp_path / "memes",
           "posted_file": tmp_path / "posted.txt"}
    for key in ("work_dir", "scripts_dir", "review_dir", "memes_dir"):
        cfg[key].mkdir()
    return cfg


def write_meme(cfg, item_id, *, caption="when the jet lands", score=78, extra_body=""):
    path = cfg["memes_dir"] / f"{item_id}.md"
    body = (
        f"clip: content/gta/recordings/rec.mkv\nstart: 12:31.5\nend: 12:44\n"
        f"caption: {caption}\ncaption_style: badge\nlayout: fit\nzoom: 1.25\nspeed: 1\n"
        f"audio: game\nmic: off\ncc: punchy\nformat: event-hook\nscore: {score}\n"
        f"title: {caption}\n---\n"
        f"1.5 | WAIT FOR IT\n9-11 | NAILED IT\n{extra_body}"
    )
    path.write_text(body)
    return path


@pytest.fixture
def cfg(tmp_path):
    return setup(tmp_path)


def test_schema_version_and_immutability_triggers(cfg):
    with db.connect(cfg) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        for name in ("publish_snapshots", "publish_public_times", "meme_provenance"):
            assert db.has_table(con, name)
        view = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='view' AND name='publish_snapshots_v'").fetchone()
        assert view is not None

    row = snapshots.capture(cfg, "clip-a", "youtube", method="api",
                            result={"id": "yt1", "url": "https://youtu.be/yt1", "privacy": "private"})
    assert row["seq"] == 1 and row["remote_id"] == "yt1"

    with db.connect(cfg) as con, pytest.raises(sqlite3.IntegrityError, match="immutable"):
        con.execute("UPDATE publish_snapshots SET caption='mutated' WHERE item_id='clip-a'")
    with db.connect(cfg) as con, pytest.raises(sqlite3.IntegrityError, match="immutable"):
        con.execute("DELETE FROM publish_snapshots WHERE item_id='clip-a'")

    assert snapshots.record_public_time(cfg, "clip-a", "youtube", "2026-12-20T12:00:00+00:00")
    assert snapshots.record_public_time(cfg, "clip-a", "youtube", "2026-12-21T12:00:00+00:00") is False
    with db.connect(cfg) as con, pytest.raises(sqlite3.IntegrityError, match="immutable"):
        con.execute("UPDATE publish_public_times SET public_at='x' WHERE item_id='clip-a'")
    with db.reader(cfg) as con:
        joined = dict(con.execute(
            "SELECT * FROM publish_snapshots_v WHERE item_id='clip-a'").fetchone())
    assert joined["public_at"] == "2026-12-20T12:00:00+00:00"


def test_snapshot_captures_meme_beats_sfx_reactions(cfg, tmp_path):
    sounds = ROOT / "assets" / "soundeffects"
    reactions = ROOT / "content" / "gta" / "memes" / "reactions"
    sounds.mkdir(parents=True, exist_ok=True)
    reactions.mkdir(parents=True, exist_ok=True)
    boom = sounds / "test-snap-boom.mp3"
    face = reactions / "test-snap-face.gif"
    boom.write_bytes(b"ID3")
    face.write_bytes(b"GIF89a")
    try:
        write_meme(cfg, "jet-crash", extra_body="6.2 | sfx:test-snap-boom.mp3\n8-10 | reaction:test-snap-face.gif\n")
        (cfg["review_dir"] / "jet-crash.txt").write_text("when the jet lands\n\n#gta6 #fail\n")
        (cfg["review_dir"] / "jet-crash.mp4").write_bytes(b"\0" * 10)
        snapshots.set_provenance(cfg, "jet-crash", "scout", provider="claude", model="opus")
        row = snapshots.capture(
            cfg, "jet-crash", "youtube", method="api",
            result={"id": "yt-jet", "url": "https://youtu.be/yt-jet", "privacy": "public",
                    "at": "2026-12-22T01:00:00+00:00"})
        assert row["kind"] == "meme"
        assert row["format"] == "event-hook" and row["caption_style"] == "badge"
        assert row["layout"] == "fit" and row["zoom"] == 1.25 and row["cc"] == "punchy"
        assert row["score"] == 78 and abs(row["duration_s"] - 12.5) < 0.01
        assert row["source_start"] == 751.5 and row["generator_mode"] == "scout"
        assert row["provider"] == "claude" and row["method"] == "api"
        beats = json.loads(row["beats_json"])
        assert beats[0][2] == "WAIT FOR IT" and beats[1][2] == "NAILED IT"
        assert json.loads(row["sfx_json"]) == [[6.2, "test-snap-boom.mp3"]]
        assert json.loads(row["reactions_json"])[0][2] == "test-snap-face.gif"
        assert "gta6" in (row["hashtags_json"] or "")
    finally:
        boom.unlink(missing_ok=True)
        face.unlink(missing_ok=True)


def test_snapshot_survives_meme_edit_and_delete(cfg):
    write_meme(cfg, "keep-me", caption="original caption", score=80)
    (cfg["review_dir"] / "keep-me.txt").write_text("original caption\n\n#gta6\n")
    snapshots.capture(cfg, "keep-me", "tiktok", method="hand",
                      result={"publish_id": "tt1", "privacy": "SELF_ONLY"})
    path = cfg["memes_dir"] / "keep-me.md"
    path.write_text("clip: x.mkv\nstart: 0\nend: 8\ncaption: EDITED AWAY\nscore: 10\n---\n")
    frozen = snapshots.list_snapshots(cfg, "keep-me")[0]
    assert frozen["caption"] == "original caption" and frozen["score"] == 80
    path.unlink()
    (cfg["review_dir"] / "keep-me.txt").unlink(missing_ok=True)
    assert snapshots.list_snapshots(cfg, "keep-me")[0]["caption"] == "original caption"
    feats = stats.features(cfg)
    assert feats["keep-me"]["caption"] == "original caption"
    assert feats["keep-me"]["feature_source"] == "snapshot"
    assert feats["keep-me"]["score"] == 80


def test_publication_record_and_mark_posted_capture_once_per_platform(cfg, monkeypatch):
    write_meme(cfg, "vid")
    (cfg["review_dir"] / "vid.mp4").write_bytes(b"x")
    (cfg["review_dir"] / "vid.txt").write_text("Title\n\n#gta6\n")
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "vid", "youtube",
                           {"id": "y1", "url": "https://youtu.be/y1", "privacy": "private"})
        publication.record(cfg, log, "vid", "tiktok",
                           {"publish_id": "t1", "status": "SEND_TO_USER_INBOX"})
    assert len(snapshots.list_snapshots(cfg, "vid")) == 2
    # Second record for the same platform does not overwrite or add a row.
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "vid", "youtube",
                           {"id": "y2", "url": "https://youtu.be/y2"})
    assert [r["remote_id"] for r in snapshots.list_snapshots(cfg, "vid") if r["platform"] == "youtube"] == ["y1"]

    config.mark_posted(cfg, ["vid"], platforms=["instagram"], by="editor", at="2026-12-22T03:00:00+00:00")
    rows = {r["platform"]: r for r in snapshots.list_snapshots(cfg, "vid")}
    assert set(rows) == {"youtube", "tiktok", "instagram"}
    assert rows["instagram"]["method"] == "hand" and rows["instagram"]["posted_by"] == "editor"
    assert not (cfg["review_dir"] / "vid.mp4").exists()


def test_provenance_first_write_wins(cfg):
    snapshots.set_provenance(cfg, "draft-1", "hand")
    snapshots.set_provenance(cfg, "draft-1", "scout", provider="claude", model="x")
    row = snapshots.get_provenance(cfg, "draft-1")
    assert row["mode"] == "hand" and row["provider"] is None


def test_backfill_dry_run_and_missing_md(cfg):
    cfg["posted_file"].write_text("gone-clip\nlive-clip\n")
    write_meme(cfg, "live-clip", caption="still here")
    db.record_upload(cfg, "gone-clip", "youtube",
                     {"id": "old", "at": "2026-01-01T00:00:00+00:00", "privacy": "private"})
    db.record_upload(cfg, "live-clip", "youtube",
                     {"id": "live", "at": "2026-01-02T00:00:00+00:00", "privacy": "private"})
    dry = snapshots.backfill(cfg, dry_run=True)
    assert {(i, p) for i, p in dry["planned"]} == {("gone-clip", "youtube"), ("live-clip", "youtube")}
    assert dry["written"] == []
    done = snapshots.backfill(cfg)
    assert len(done["written"]) == 2
    by_id = {r["item_id"]: r for r in snapshots.list_snapshots(cfg)}
    assert by_id["gone-clip"]["backfilled"] == 1 and by_id["gone-clip"]["kind"] == "unknown"
    assert by_id["gone-clip"]["method"] == "api"
    assert by_id["live-clip"]["caption"] == "still here" and by_id["live-clip"]["backfilled"] == 1
    assert by_id["live-clip"]["account"] == "gta"
    assert snapshots.backfill(cfg)["planned"] == []


def test_export_csv_and_cli(cfg, monkeypatch, tmp_path, capsys):
    write_meme(cfg, "csv-clip")
    snapshots.capture(cfg, "csv-clip", "youtube", result={"id": "1"})
    dest = tmp_path / "out.csv"
    assert snapshots.export_csv(cfg, dest) == 1
    text = dest.read_text()
    assert "csv-clip" in text and "youtube" in text and "item_id" in text.splitlines()[0]

    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr("sys.argv", ["storypipe", "snapshots", "export", "--csv", str(dest)])
    cli.main()
    assert "1 row" in capsys.readouterr().out

    monkeypatch.setattr("sys.argv", ["storypipe", "provenance", "hand-draft", "hand"])
    cli.main()
    assert snapshots.get_provenance(cfg, "hand-draft")["mode"] == "hand"
    assert "hand-draft -> hand" in capsys.readouterr().out

    (cfg["review_dir"] / "hand-post.mp4").write_bytes(b"x")
    (cfg["review_dir"] / "hand-post.txt").write_text("Hand title\n\n#gta6\n")
    write_meme(cfg, "hand-post", caption="Hand title")
    monkeypatch.setattr("sys.argv", [
        "storypipe", "posted", "hand-post", "--platform", "yt", "--url", "https://youtu.be/handpost1", "--by", "alex",
        "--at", "2026-12-22T04:00:00+00:00"])
    cli.main()
    row = snapshots.list_snapshots(cfg, "hand-post")[0]
    assert row["posted_by"] == "alex" and row["method"] == "hand"
    assert row["platform"] == "youtube"


def test_features_prefers_snapshot_over_live(cfg):
    write_meme(cfg, "snap-first", caption="from snapshot", score=90)
    snapshots.capture(cfg, "snap-first", "youtube", result={"id": "1"})
    write_meme(cfg, "snap-first", caption="from live file", score=11)
    (cfg["scripts_dir"] / "live-story.md").write_text(
        "title: Live Story\nid: live-story\nhook: A hook\n---\nBody words here.\n")
    feats = stats.features(cfg)
    assert feats["snap-first"]["caption"] == "from snapshot"
    assert feats["snap-first"]["feature_source"] == "snapshot"
    assert feats["live-story"]["feature_source"] == "live"
    assert feats["live-story"]["hook"] == "A hook"


def test_migrate_existing_v1_db(tmp_path):
    cfg = setup(tmp_path)
    path = cfg["work_dir"] / "pipeline.db"
    with sqlite3.connect(path) as con:
        con.executescript(db.SCHEMA)
        con.execute("PRAGMA user_version = 1")
    with db.connect(cfg) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert db.has_table(con, "publish_snapshots")
        # triggers fire
        con.execute("""
            INSERT INTO publish_snapshots
                (item_id, platform, seq, captured_at, backfilled)
            VALUES ('x', 'youtube', 1, 't', 0)""")
        with pytest.raises(sqlite3.IntegrityError):
            con.execute("DELETE FROM publish_snapshots WHERE item_id='x'")


def test_posted_then_stats_link_fills_youtube_id(cfg):
    write_meme(cfg, "hand-yt", caption="hand posted")
    (cfg["review_dir"] / "hand-yt.mp4").write_bytes(b"x")
    (cfg["review_dir"] / "hand-yt.txt").write_text("hand posted\n\n#gta6\n")
    config.mark_posted(cfg, ["hand-yt"], platforms=["youtube"], by="alex")
    first = snapshots.latest_snapshot(cfg, "hand-yt", "youtube")
    assert first["seq"] == 1 and first["remote_id"] is None and first["caption"] == "hand posted"
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "hand-yt", "youtube",
                           {"id": "linked1", "url": "https://youtu.be/linked1", "method": "hand"})
    rows = snapshots.list_snapshots(cfg, "hand-yt")
    assert [r["seq"] for r in rows] == [1, 2]
    assert rows[0]["remote_id"] is None
    assert rows[1]["remote_id"] == "linked1" and rows[1]["caption"] == "hand posted"
    assert rows[1]["method"] == "hand"


def test_features_prefer_youtube_and_keep_measured_duration(cfg):
    write_meme(cfg, "multi", caption="youtube caption")
    snapshots.capture(cfg, "multi", "youtube", method="api", result={"id": "yt"})
    write_meme(cfg, "multi", caption="instagram later")
    snapshots.capture(cfg, "multi", "instagram", method="hand", result={"id": "ig"})
    feats = stats.features(cfg)
    assert feats["multi"]["caption"] == "youtube caption"
    assert "duration_s" not in feats["multi"]
    db.record_upload(cfg, "multi", "youtube", {"id": "yt", "at": "2026-12-01T00:00:00Z"})
    with db.connect(cfg) as con, con:
        con.execute("INSERT INTO stats (item_id, platform, snapshot, day, duration_s, privacy, views) VALUES (?,?,?,?,?,?,?)",
                    ("multi", "youtube", "latest", "2026-12-02", 40.0, "public", 10))
    row = next(r for r in stats.report(cfg)["rows"] if r["item_id"] == "multi")
    assert row["duration_s"] == 40.0
    assert row["caption"] == "youtube caption"


def test_posted_without_platform_does_not_invent_youtube(cfg):
    write_meme(cfg, "unknown-plat")
    (cfg["review_dir"] / "unknown-plat.mp4").write_bytes(b"x")
    config.mark_posted(cfg, ["unknown-plat"])
    assert snapshots.list_snapshots(cfg, "unknown-plat") == []
    frozen = snapshots.read_freeze(cfg, "unknown-plat")
    assert frozen["creative"]["caption"] == "when the jet lands"


def test_posted_then_edit_then_link_keeps_frozen_caption(cfg):
    write_meme(cfg, "freeze-me", caption="PUBLISH TIME")
    (cfg["review_dir"] / "freeze-me.mp4").write_bytes(b"x")
    (cfg["review_dir"] / "freeze-me.txt").write_text("PUBLISH TIME\n\n#gta6\n")
    config.mark_posted(cfg, ["freeze-me"])  # Storydesk MARK POSTED: no --platform
    assert snapshots.list_snapshots(cfg, "freeze-me") == []
    write_meme(cfg, "freeze-me", caption="EDITED LATER")
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "freeze-me", "youtube",
                           {"id": "ytfreeze", "url": "https://youtu.be/ytfreeze", "method": "hand"})
    row = snapshots.list_snapshots(cfg, "freeze-me")[0]
    assert row["caption"] == "PUBLISH TIME"
    assert row["published_caption"].startswith("PUBLISH TIME")
    assert row["method"] == "hand" and row["remote_id"] == "ytfreeze"
    assert row["backfilled"] == 0


def test_late_posted_rerun_does_not_freeze_edited_draft(cfg):
    write_meme(cfg, "already-posted", caption="PUBLISH TIME")
    cfg["posted_file"].write_text("already-posted\n")
    write_meme(cfg, "already-posted", caption="EDITED LATER")
    (cfg["review_dir"] / "already-posted.mp4").write_bytes(b"x")
    (cfg["review_dir"] / "already-posted.txt").write_text("EDITED LATER\n\n#gta6\n")
    config.mark_posted(cfg, ["already-posted"], platforms=["youtube"], by="alex")
    assert snapshots.read_freeze(cfg, "already-posted") is None
    rows = snapshots.list_snapshots(cfg, "already-posted")
    assert rows and rows[0]["backfilled"] == 1
    assert rows[0]["caption"] == "EDITED LATER"


def test_recover_without_freeze_is_backfilled(cfg):
    write_meme(cfg, "old-api", caption="edited after upload")
    db.record_upload(cfg, "old-api", "youtube",
                     {"id": "ytold", "url": "https://youtu.be/ytold", "privacy": "private"})
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "old-api", "youtube", {
            "id": "ytold", "url": "https://youtu.be/ytold", "privacy": "private"})
    row = snapshots.list_snapshots(cfg, "old-api")[0]
    assert row["backfilled"] == 1 and row["remote_id"] == "ytold"


def test_deleted_meme_keeps_gta_account(cfg):
    write_meme(cfg, "gone-gta")
    snapshots.set_provenance(cfg, "gone-gta", "hand")
    (cfg["memes_dir"] / "gone-gta.md").unlink()
    db.upsert_item(cfg, "gone-gta", kind="meme")
    row = snapshots.capture(cfg, "gone-gta", "youtube", method="hand", result={})
    assert row["account"] == "gta" and row["kind"] == "meme"


def test_pull_records_public_time(cfg, monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from storypipe import publish

    write_meme(cfg, "pub-clip")
    snapshots.capture(cfg, "pub-clip", "youtube", method="api",
                      result={"id": "ytpub", "privacy": "private"})
    db.record_upload(cfg, "pub-clip", "youtube", {"id": "ytpub", "privacy": "private"})

    def videos(**params):
        return {"items": [{"id": "ytpub", "statistics": {"viewCount": "3"},
                           "contentDetails": {"duration": "PT12S"},
                           "status": {"privacyStatus": "public"},
                           "snippet": {"title": "T", "publishedAt": "2026-12-21T08:00:00Z"}}]}

    monkeypatch.setattr(publish, "youtube_client",
                        lambda *a, **k: SimpleNamespace(videos=lambda: SimpleNamespace(
                            list=lambda **kw: SimpleNamespace(execute=lambda: videos(**kw)))))
    monkeypatch.setattr(publish, "youtube_analytics_client",
                        lambda *a: (_ for _ in ()).throw(SystemExit("no analytics")))
    stats.pull(cfg, datetime(2026, 12, 22, tzinfo=timezone.utc))
    row = snapshots.list_snapshots(cfg, "pub-clip")[0]
    assert row["public_at"] == "2026-12-21T08:00:00Z"
    stats.pull(cfg, datetime(2026, 12, 23, tzinfo=timezone.utc))
    assert snapshots.list_snapshots(cfg, "pub-clip")[0]["public_at"] == "2026-12-21T08:00:00Z"


def test_scout_failed_render_does_not_leave_provenance(tmp_path, monkeypatch):
    from storypipe import scout

    cfg = {"work_dir": tmp_path / "work", "memes_dir": tmp_path / "memes", "review_dir": tmp_path / "review"}
    cfg["work_dir"].mkdir()
    cfg["memes_dir"].mkdir()
    cfg["review_dir"].mkdir()
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")
    path_holder = {}

    def boom(_cfg, path):
        path_holder["id"] = Path(path).stem
        raise SystemExit("render failed")

    monkeypatch.setattr(scout.meme, "run", boom)
    monkeypatch.setattr(scout.llm, "choice", lambda *a, **k: ("claude", None))
    monkeypatch.setattr(scout, "locate", lambda *a, **k: dict(keep=True, why="", payoff=10, stages=1))
    monkeypatch.setattr(scout, "select_cut",
                        lambda *a, **k: (dict(start=0, end=12, speed=1, layout="fit",
                                              zoom=1, audio="game", beats=[], events=[]), True))
    monkeypatch.setattr(scout, "captions", lambda *a, **k: ["boom"])
    monkeypatch.setattr(scout, "covered", lambda *a, **k: False)
    results = scout.finish(cfg, video, dict(peak=10, start=0, end=20, clip_score=80))
    assert results[0][0] == "SKIPPED"
    assert path_holder.get("id")
    assert snapshots.get_provenance(cfg, path_holder["id"]) is None
    assert not list(cfg["memes_dir"].glob("*.md"))


def test_youtube_public_capture_leaves_public_time_for_pull(cfg, monkeypatch):
    from datetime import datetime, timezone
    from types import SimpleNamespace
    from storypipe import publish

    write_meme(cfg, "yt-public")
    snapshots.capture(cfg, "yt-public", "youtube", method="api",
                      result={"id": "ytpub2", "privacy": "public",
                              "at": "2026-12-22T01:00:00+00:00"})
    assert snapshots.list_snapshots(cfg, "yt-public")[0]["public_at"] is None
    db.record_upload(cfg, "yt-public", "youtube", {"id": "ytpub2", "privacy": "public"})

    def videos(**params):
        return {"items": [{"id": "ytpub2", "statistics": {"viewCount": "3"},
                           "contentDetails": {"duration": "PT12S"},
                           "status": {"privacyStatus": "public"},
                           "snippet": {"title": "T", "publishedAt": "2026-12-21T08:00:00Z"}}]}

    monkeypatch.setattr(publish, "youtube_client",
                        lambda *a, **k: SimpleNamespace(videos=lambda: SimpleNamespace(
                            list=lambda **kw: SimpleNamespace(execute=lambda: videos(**kw)))))
    monkeypatch.setattr(publish, "youtube_analytics_client",
                        lambda *a: (_ for _ in ()).throw(SystemExit("no analytics")))
    stats.pull(cfg, datetime(2026, 12, 22, tzinfo=timezone.utc))
    assert snapshots.list_snapshots(cfg, "yt-public")[0]["public_at"] == "2026-12-21T08:00:00Z"


def test_link_copies_hand_public_time_onto_new_seq(cfg):
    write_meme(cfg, "hand-at", caption="hand posted")
    (cfg["review_dir"] / "hand-at.mp4").write_bytes(b"x")
    config.mark_posted(cfg, ["hand-at"], platforms=["youtube"], by="alex",
                       at="2026-12-20T10:00:00+00:00")
    first = snapshots.list_snapshots(cfg, "hand-at")[0]
    assert first["seq"] == 1 and first["public_at"] == "2026-12-20T10:00:00+00:00"
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "hand-at", "youtube",
                           {"id": "linked2", "url": "https://youtu.be/linked2", "method": "hand"})
    rows = snapshots.list_snapshots(cfg, "hand-at")
    assert [r["seq"] for r in rows] == [1, 2]
    assert rows[1]["remote_id"] == "linked2"
    assert rows[1]["public_at"] == "2026-12-20T10:00:00+00:00"


def test_backfill_old_stats_link_receipt_is_hand(cfg):
    cfg["posted_file"].write_text("linked-hand\n")
    write_meme(cfg, "linked-hand")
    db.record_upload(cfg, "linked-hand", "youtube",
                     {"id": "handyt", "url": "https://youtu.be/handyt",
                      "at": "2026-01-03T00:00:00+00:00"})
    publication.path(cfg).write_text(json.dumps({
        "linked-hand": {"youtube": {"id": "handyt", "url": "https://youtu.be/handyt"}}
    }))
    snapshots.backfill(cfg)
    row = snapshots.list_snapshots(cfg, "linked-hand")[0]
    assert row["method"] == "hand" and row["remote_id"] == "handyt"


def test_backfill_tiktok_and_instagram_api_receipts_are_api(cfg):
    cfg["posted_file"].write_text("tt-ig\n")
    write_meme(cfg, "tt-ig")
    db.record_upload(cfg, "tt-ig", "tiktok",
                     {"publish_id": "tt1", "status": "PUBLISH_COMPLETE", "at": "2026-01-04T00:00:00+00:00"})
    db.record_upload(cfg, "tt-ig", "instagram",
                     {"id": "ig1", "url": "https://instagram.com/reel/ig1", "at": "2026-01-04T00:01:00+00:00"})
    publication.path(cfg).write_text(json.dumps({
        "tt-ig": {
            "tiktok": {"publish_id": "tt1", "status": "PUBLISH_COMPLETE", "mode": "direct"},
            "instagram": {"id": "ig1", "url": "https://instagram.com/reel/ig1", "status": "PUBLISH_COMPLETE"},
        }
    }))
    snapshots.backfill(cfg)
    by_platform = {r["platform"]: r for r in snapshots.list_snapshots(cfg, "tt-ig")}
    assert by_platform["tiktok"]["method"] == "api" and by_platform["tiktok"]["remote_id"] == "tt1"
    assert by_platform["instagram"]["method"] == "api" and by_platform["instagram"]["remote_id"] == "ig1"


def test_scout_provenance_failure_still_reports_result(tmp_path, monkeypatch):
    from storypipe import scout

    cfg = {"work_dir": tmp_path / "work", "memes_dir": tmp_path / "memes", "review_dir": tmp_path / "review"}
    cfg["work_dir"].mkdir()
    cfg["memes_dir"].mkdir()
    cfg["review_dir"].mkdir()
    video = tmp_path / "rec.mov"
    video.write_bytes(b"x")

    monkeypatch.setattr(scout.meme, "run", lambda _cfg, path: 9.5)
    monkeypatch.setattr(scout.llm, "choice",
                        lambda *a, **k: (_ for _ in ()).throw(SystemExit("no model")))
    monkeypatch.setattr(scout, "locate", lambda *a, **k: dict(keep=True, why="", payoff=10, stages=1))
    monkeypatch.setattr(scout, "select_cut",
                        lambda *a, **k: (dict(start=0, end=12, speed=1, layout="fit",
                                              zoom=1, audio="game", beats=[], events=[]), True))
    monkeypatch.setattr(scout, "captions", lambda *a, **k: ["boom"])
    monkeypatch.setattr(scout, "covered", lambda *a, **k: False)
    results = scout.finish(cfg, video, dict(peak=10, start=0, end=20, clip_score=80))
    assert results[0][0] == "RESULT"
    assert "9.5s" in results[0][1]
    assert list(cfg["memes_dir"].glob("*.md"))
