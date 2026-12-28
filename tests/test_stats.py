import sqlite3
import sys
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from storypipe import cli, config, db, handpost, publication, publish, snapshots, stats


def setup(tmp_path):
    cfg = {**config.load(), "work_dir": tmp_path / "work", "scripts_dir": tmp_path / "scripts",
           "review_dir": tmp_path / "review",
           "memes_dir": tmp_path / "memes", "posted_file": tmp_path / "posted.txt"}
    for key in ("scripts_dir", "memes_dir", "review_dir"):
        cfg[key].mkdir()
    return cfg


REAL_CHANNEL_UPLOADS = stats.channel_uploads


@pytest.fixture(autouse=True)
def channel_without_a_fake_is_empty(monkeypatch):
    """Tests about recorded uploads fake only videos.list; the listing is real for a client that has channels."""
    monkeypatch.setattr(stats, "channel_uploads", lambda yt: REAL_CHANNEL_UPLOADS(yt) if hasattr(yt, "channels") else [])


def endpoint(answer):
    return SimpleNamespace(list=lambda **kwargs: SimpleNamespace(execute=lambda: answer(**kwargs)))


def test_pull_and_report_shorts_snapshots(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    (cfg["scripts_dir"] / "story.md").write_text(
        "title: The title\nid: reddit\nhook: The hook\nvoice: male\n---\nThe story here.\n")
    for n in range(51):
        db.record_upload(cfg, "reddit" if n == 0 else str(n), "youtube",
                         {"id": f"yt{n}", "at": "2026-12-01T10:00:00Z"})
    pages = []

    def videos(**params):
        ids = params["id"].split(",")
        pages.append(len(ids))
        return {"items": [{"id": "yt0", "statistics": {"viewCount": "100", "likeCount": "7"},
                           "contentDetails": {"duration": "PT40S"}, "status": {"privacyStatus": "public"},
                           "snippet": {"title": "Title", "publishedAt": "2026-12-02T10:00:00Z"}}]
                if "yt0" in ids else []}

    def query(**params):
        assert params["filters"] == "video==yt0"
        if params["dimensions"] == "video,creatorContentType":
            return {"columnHeaders": [{"name": n} for n in (
                "video", "creatorContentType", "engagedViews", "averageViewDuration", "averageViewPercentage")],
                    "rows": [["yt0", "SHORTS", 60, 30, 75]]}
        assert params["metrics"] == "audienceWatchRatio"
        return {"columnHeaders": [{"name": "elapsedVideoTimeRatio"}, {"name": "audienceWatchRatio"}],
                "rows": [[0.07, 1.2], [0.08, 0.8]]}

    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: SimpleNamespace(videos=lambda: endpoint(videos)))
    monkeypatch.setattr(publish, "youtube_analytics_client", lambda *a: SimpleNamespace(
        reports=lambda: SimpleNamespace(query=lambda **params: SimpleNamespace(execute=lambda: query(**params)))))
    when = datetime(2026, 12, 7, 10, tzinfo=timezone.utc)
    stats.pull(cfg, when)
    stats.pull(cfg, when)

    assert pages == [50, 1, 50, 1]
    data = stats.report(cfg, when)
    by_id = {row["item_id"]: row for row in data["rows"]}
    row = by_id["reddit"]
    assert row["views"] == 100 and row["engaged_views"] == 60
    assert row["content_type"] == "SHORTS" and row["avg_view_pct"] == 75
    assert abs(row["kept_3s"] - 1) < 1e-6 and len(row["retention"]) == 2
    assert (row["hook"], row["words"], row["voice"], row["age_days"]) == ("The hook", 5, "am_michael", 5)
    assert row["platform"] == "youtube" and row["views_24h"] == 100 and row["views_72h"] == 100
    assert row["views_7d"] is None
    assert by_id["50"]["privacy"] == "gone"
    assert data["groups"]["kind"][0]["n"] == 1
    with db.connect(cfg) as con:
        assert con.execute("SELECT COUNT(*) FROM stats WHERE snapshot='latest'").fetchone()[0] == 51
        buckets = {r[0] for r in con.execute("SELECT snapshot FROM stats WHERE item_id='reddit'")}
        assert buckets == {"latest", "24h", "72h"}


def test_link_matches_unique_titles_only_and_dry_run_leaves_no_link(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    cfg["posted_file"].write_text("one\ntwo\nthree\n")
    db.import_existing(cfg)
    for item_id, title in [("one", "Real title"), ("two", "Same title"), ("three", "Same title")]:
        (cfg["scripts_dir"] / f"{item_id}.md").write_text(f"title: {title}\nid: {item_id}\n---\nbody")
    yt = SimpleNamespace(channels=lambda: endpoint(lambda **_: {"items": [
        {"contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}),
        playlistItems=lambda: endpoint(lambda **_: {"items": [
            {"snippet": {"title": title}, "contentDetails": {"videoId": rid}}
            for title, rid in [("Real title #Shorts", "remote-one"), ("Same title", "remote-two")]]}))
    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: yt)

    assert stats.link(cfg, dry_run=True) == {"one": "remote-one"}
    assert db.uploads(cfg) == []
    assert stats.link(cfg) == {"one": "remote-one"}
    assert db.uploads(cfg)[0]["remote_id"] == "remote-one"
    assert db.import_existing(cfg) == []


def test_data_api_snapshots_survive_missing_analytics_oauth(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    for item_id, privacy in (("public", "public"), ("private", "private")):
        db.record_upload(cfg, item_id, "youtube", {"id": privacy})
    yt = SimpleNamespace(videos=lambda: endpoint(lambda **_: {"items": [
        {"id": privacy, "status": {"privacyStatus": privacy},
         "statistics": {"viewCount": "100" if privacy == "public" else "0"}}
        for privacy in ("public", "private")]}))
    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: yt)

    def no_scope(*args):
        raise SystemExit("Sign in again to allow analytics.")

    monkeypatch.setattr(publish, "youtube_analytics_client", no_scope)

    assert stats.pull(cfg)
    data = stats.report(cfg)
    private, public = data["rows"]
    assert (private["privacy"], private["views"]) == ("private", 0)
    assert (public["privacy"], public["views"]) == ("public", 100)
    assert public["avg_view_pct"] is None and public["kept_3s"] is None
    assert data["groups"]["kind"][0]["views"] == 100


def test_analytics_access_error_and_empty_data_keep_counts_and_null_retention(tmp_path, monkeypatch):
    from googleapiclient.errors import HttpError
    from httplib2 import Response

    cfg = setup(tmp_path)
    ids = ["fresh", "forbidden"]
    for item_id in ids:
        db.record_upload(cfg, item_id, "youtube", {"id": item_id})
    yt = SimpleNamespace(videos=lambda: endpoint(lambda **_: {"items": [
        {"id": item_id, "status": {"privacyStatus": "public"}, "statistics": {"viewCount": "5"},
         "contentDetails": {"duration": "PT40S"}} for item_id in ids]}))

    playback = []
    fail_retention = False

    def query(**params):
        if params["dimensions"] == "video,creatorContentType":
            if params["sort"].lstrip("-") not in params["metrics"].split(","):  # as the real API does
                raise HttpError(Response({"status": "400"}), b'{"error":{"message":"sort is not selected in metrics"}}')
            playback.append(params["filters"])
            return {"rows": []}
        if params["filters"] == "video==forbidden" and fail_retention:
            raise HttpError(Response({"status": "403"}), b'{"error":{"message":"Scope or API disabled"}}')
        if params["filters"] == "video==forbidden":
            return {"columnHeaders": [{"name": "elapsedVideoTimeRatio"}, {"name": "audienceWatchRatio"}],
                    "rows": [[.05, .8], [.1, .7]]}
        return {"rows": []}

    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: yt)
    monkeypatch.setattr(publish, "youtube_analytics_client", lambda *a: SimpleNamespace(
        reports=lambda: SimpleNamespace(query=lambda **params: SimpleNamespace(execute=lambda: query(**params)))))

    assert stats.pull(cfg)
    assert abs(stats.report(cfg)["rows"][0]["kept_3s"] - .75) < 1e-6
    fail_retention = True
    assert stats.pull(cfg)
    assert playback == ["video==forbidden,fresh"] * 2
    by_id = {row["item_id"]: row for row in stats.report(cfg)["rows"]}
    forbidden, fresh = by_id["forbidden"], by_id["fresh"]
    assert forbidden["analytics_status"] == "HTTP 403"
    assert fresh["analytics_status"] == "pending"
    for row in (forbidden, fresh):
        assert row["views"] == 5 and "avg_view_pct" in row and row["avg_view_pct"] is None
        assert row["kept_3s"] is None and row["retention"] == []


def test_report_is_read_only_even_with_unimported_files(tmp_path, monkeypatch, capsys):
    cfg = setup(tmp_path)
    db.upsert_item(cfg, "stale", status="draft")
    (cfg["review_dir"] / "stale.mp4").touch()
    config.write_json(cfg["work_dir"] / "published.json", {"from-log": {"youtube": {"id": "yt"}}})
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(sys, "argv", ["storypipe", "stats", "--json"])

    path = cfg["work_dir"] / "pipeline.db"
    before = path.read_bytes()
    cli.main()
    assert '"remote_id": "yt"' in capsys.readouterr().out
    assert path.read_bytes() == before
    assert db.items(cfg)[0]["status"] == "draft"


def test_stats_link_uses_archived_uploaded_captions_and_title_limit(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    for n in (1, 2):
        item_id = f"story-p{n}"
        (cfg["scripts_dir"] / f"{item_id}.md").write_text(
            f"title: Same original title\nid: {item_id}\npart: {n}/2\n---\nStory")
        (cfg["review_dir"] / f"{item_id}.txt").write_text(f"Edited part {n} " + "x" * 120)
        config.mark_posted(cfg, [item_id])
    yt = SimpleNamespace(channels=lambda: endpoint(lambda **_: {"items": [
        {"contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}),
        playlistItems=lambda: endpoint(lambda **_: {"items": [
            {"snippet": {"title": f"Edited part {n} " + "x" * 77 + " #Shorts"},
             "contentDetails": {"videoId": f"remote{n}"}} for n in (1, 2)]}))
    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: yt)
    assert stats.link(cfg, dry_run=True) == {"story-p1": "remote1", "story-p2": "remote2"}


def test_zero_duration_does_not_create_length_group():
    rows = [{"privacy": "public", "duration_s": 0, "views": 12}]
    assert stats.groups(rows)["duration_s"] == []


def test_link_rechecks_upload_log_after_matching(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    cfg["posted_file"].write_text("old\n")
    (cfg["review_dir"] / "old.txt").write_text("Uploaded title")

    def uploads(**_):
        with publication.locked(cfg) as log:
            publication.record(cfg, log, "other", "youtube", {"id": "taken"})
        return {"items": [{"snippet": {"title": "Uploaded title"}, "contentDetails": {"videoId": "taken"}}]}

    yt = SimpleNamespace(channels=lambda: endpoint(lambda **_: {"items": [
        {"contentDetails": {"relatedPlaylists": {"uploads": "uploads"}}}]}),
        playlistItems=lambda: endpoint(uploads))
    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: yt)

    assert stats.link(cfg) == {}
    assert list(publication.read(cfg)) == ["other"]


def test_youtube_pull_failure_prints_real_error(tmp_path, monkeypatch, capsys):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "youtube", {"id": "yt1"})

    def boom(*_a, **_k):
        raise RuntimeError("quota exceeded for videos.list")

    monkeypatch.setattr(publish, "youtube_client", boom)
    assert stats.pull(cfg) is False
    assert "quota exceeded for videos.list" in capsys.readouterr().out


def test_instagram_and_tiktok_posts_appear_in_report(tmp_path):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T10:00:00+00:00"})
    db.record_upload(cfg, "clip", "tiktok", {"publish_id": "v_pub_1", "privacy": "SELF_ONLY",
                                            "at": "2026-12-20T10:00:00+00:00"})
    rows = {(row["item_id"], row["platform"]): row for row in stats.report(cfg)["rows"]}
    assert ("clip", "instagram") in rows and ("clip", "tiktok") in rows
    assert rows[("clip", "instagram")]["remote_id"] == "ig1"
    assert rows[("clip", "tiktok")]["remote_id"] == "v_pub_1"


def test_missing_instagram_credentials_do_not_invent_numbers(tmp_path, capsys, monkeypatch):
    # Blank, not unset: loading the config refills unset variables from a developer's .env.
    monkeypatch.setenv("IG_USER_ID", "")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "")
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T10:00:00+00:00"})
    stats.pull(cfg, platform="instagram")
    assert "IG_USER_ID" in capsys.readouterr().out
    with db.connect(cfg) as con:
        assert con.execute("SELECT COUNT(*) FROM stats").fetchone()[0] == 0


def test_manual_and_csv_entry_write_platform_rows(tmp_path):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T00:00:00+00:00"})
    db.record_upload(cfg, "clip", "tiktok", {"id": "tt1", "privacy": "public",
                                            "public_at": "2026-12-20T00:00:00+00:00"})
    when = datetime(2026, 12, 21, 6, tzinfo=timezone.utc)
    stats.record_manual(cfg, "clip", "instagram", {"views": 40, "likes": 3, "reach": 30}, when)
    csv_path = tmp_path / "tiktok.csv"
    csv_path.write_text("item_id,platform,views,likes,comments,shares,saves,public_at\n"
                        "clip,tiktok,90,8,2,1,4,2026-12-20T00:00:00+00:00\n")
    stats.import_csv(cfg, csv_path, when)
    with db.connect(cfg) as con:
        rows = {(r["platform"], r["snapshot"]): dict(r) for r in con.execute("SELECT * FROM stats")}
    assert rows[("instagram", "latest")]["views"] == 40
    assert rows[("instagram", "latest")]["source"] == "manual"
    assert rows[("instagram", "24h")]["views"] == 40
    assert rows[("tiktok", "latest")]["views"] == 90
    assert rows[("tiktok", "latest")]["source"] == "import"
    report = {(r["item_id"], r["platform"]): r for r in stats.report(cfg, when)["rows"]}
    assert report[("clip", "instagram")]["views"] == 40
    assert report[("clip", "tiktok")]["views"] == 90


def test_late_pull_fills_reached_age_buckets_with_actual_age(tmp_path):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T00:00:00+00:00"})
    first = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)  # 84 hours later
    stats.record_manual(cfg, "clip", "instagram", {"views": 12}, first)
    with db.connect(cfg) as con:
        rows = {r["snapshot"]: dict(r) for r in con.execute("SELECT * FROM stats WHERE platform='instagram'")}
    assert set(rows) == {"latest", "24h", "72h"}
    assert abs(rows["24h"]["age_hours"] - 84) < 1e-6
    assert abs(rows["72h"]["age_hours"] - 84) < 1e-6
    later = datetime(2026, 12, 27, 1, tzinfo=timezone.utc)  # 169 hours
    stats.record_manual(cfg, "clip", "instagram", {"views": 20}, later)
    with db.connect(cfg) as con:
        rows = {r["snapshot"]: dict(r) for r in con.execute("SELECT * FROM stats WHERE platform='instagram'")}
    assert rows["24h"]["views"] == 12
    assert rows["7d"]["views"] == 20
    assert abs(rows["7d"]["age_hours"] - 169) < 1e-6
    due = stats.due(cfg, later)
    assert due == []


def test_due_view_lists_missing_buckets(tmp_path):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T00:00:00+00:00"})
    when = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)  # 36 hours
    due = stats.due(cfg, when)
    assert [(row["platform"], row["snapshot"], row["overdue"]) for row in due] == [("instagram", "24h", False)]
    overdue = stats.due(cfg, datetime(2026, 12, 22, 12, tzinfo=timezone.utc))  # 60 hours
    assert overdue[0]["snapshot"] == "24h" and overdue[0]["overdue"] is True


def test_platform_keys_do_not_overwrite(tmp_path):
    cfg = setup(tmp_path)
    when = datetime(2026, 12, 22, tzinfo=timezone.utc)
    db.record_upload(cfg, "clip", "youtube", {"id": "yt1", "privacy": "public",
                                             "at": "2026-12-20T00:00:00+00:00"})
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T00:00:00+00:00"})
    stats.record_manual(cfg, "clip", "youtube", {"views": 5, "privacy": "public"}, when,
                        public_at="2026-12-20T00:00:00+00:00")
    stats.record_manual(cfg, "clip", "instagram", {"views": 50}, when)
    with db.connect(cfg) as con:
        views = {(r["platform"], r["snapshot"]): r["views"] for r in con.execute("SELECT * FROM stats")}
    assert views[("youtube", "latest")] == 5
    assert views[("instagram", "latest")] == 50
    assert views[("youtube", "24h")] == 5
    assert views[("instagram", "24h")] == 50


def test_manual_link_records_instagram_remote_id(tmp_path):
    cfg = setup(tmp_path)
    assert stats.link(cfg, platform="instagram", item_id="clip", remote_id="ig99",
                      public_at="2026-12-20T00:00:00+00:00") == {"clip": "ig99"}
    assert db.uploads(cfg, "clip")[0]["remote_id"] == "ig99"
    assert publication.read(cfg)["clip"]["instagram"]["public_at"] == "2026-12-20T00:00:00+00:00"


def test_private_youtube_has_no_public_age(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "youtube", {"id": "yt1", "at": "2026-12-20T00:00:00+00:00"})
    yt = SimpleNamespace(videos=lambda: endpoint(lambda **_: {"items": [
        {"id": "yt1", "status": {"privacyStatus": "private"}, "statistics": {"viewCount": "0"},
         "snippet": {"publishedAt": "2026-12-20T00:00:00Z"}}]}))
    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: yt)
    monkeypatch.setattr(publish, "youtube_analytics_client", lambda *a: None)
    when = datetime(2026, 12, 22, tzinfo=timezone.utc)
    assert stats.pull(cfg, when)
    row = stats.report(cfg, when)["rows"][0]
    assert row["privacy"] == "private" and row["public_at"] is None
    assert stats.due(cfg, when) == []


def test_hand_post_starts_the_stats_clock_and_a_correction_moves_it(tmp_path):
    cfg = setup(tmp_path)
    when = datetime(2026, 12, 22, tzinfo=timezone.utc)
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "clip", "tiktok", {"publish_id": "v_pub_1", "privacy": "SELF_ONLY"})
    assert stats.due(cfg, when) == []  # uploaded, but not public yet
    handpost.record(cfg, "clip", "tiktok", remote_id="7123", at="2026-12-20T12:00:00Z")
    assert [(d["snapshot"], d["age_hours"]) for d in stats.due(cfg, when)] == [("24h", 36)]
    handpost.record(cfg, "clip", "tiktok", remote_id="7123", at="2026-12-21T12:00:00Z")
    assert stats.due(cfg, when) == []


def test_youtube_pull_records_public_time_on_the_publish_snapshot(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "clip", "youtube", {"id": "yt1", "privacy": "private"})
    yt = SimpleNamespace(videos=lambda: endpoint(lambda **_: {"items": [
        {"id": "yt1", "status": {"privacyStatus": "public"}, "statistics": {"viewCount": "7"},
         "snippet": {"publishedAt": "2026-12-20T00:00:00Z"}}]}))
    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: yt)
    monkeypatch.setattr(publish, "youtube_analytics_client", lambda *a: None)
    when = datetime(2026, 12, 21, 6, tzinfo=timezone.utc)
    assert stats.pull(cfg, when, platform="youtube")
    assert snapshots.latest_snapshot(cfg, "clip", "youtube")
    assert snapshots.list_snapshots(cfg, "clip")[0]["public_at"] == "2026-12-20T00:00:00Z"
    assert stats.report(cfg, when)["rows"][0]["views_24h"] == 7


def test_link_by_hand_waits_for_every_intended_platform(tmp_path):
    cfg = {**setup(tmp_path), "publish": {"intended": ["youtube", "instagram"]}}
    (cfg["review_dir"] / "clip.mp4").write_bytes(b"x")
    stats.link(cfg, platform="instagram", item_id="clip", remote_id="ig99")
    assert (cfg["review_dir"] / "clip.mp4").exists() and config.posted(cfg) == set()
    assert db.uploads(cfg, "clip")[0]["method"] == "hand"
    stats.link(cfg, platform="youtube", item_id="clip", remote_id="yt9999")
    assert not (cfg["review_dir"] / "clip.mp4").exists() and config.posted(cfg) == {"clip"}


def old_database(cfg, stats_sql, extra=()):
    path = cfg["work_dir"] / "pipeline.db"
    path.parent.mkdir(parents=True)
    with sqlite3.connect(path) as con:
        con.executescript("""
            CREATE TABLE items (id TEXT PRIMARY KEY, kind TEXT, status TEXT, error TEXT, created TEXT, updated TEXT);
            CREATE TABLE uploads (item_id TEXT NOT NULL, platform TEXT NOT NULL, remote_id TEXT, url TEXT,
                privacy TEXT, at TEXT, publish_at TEXT, PRIMARY KEY (item_id, platform));
            INSERT INTO uploads VALUES ('clip', 'youtube', 'yt1', 'u', 'public', '2026-12-20T00:00:00Z', NULL);""")
        con.executescript(stats_sql)
        for statement in extra:
            con.execute(statement)
        con.execute("PRAGMA user_version = 2")


def check_migrated(cfg):
    assert stats.report(cfg)["rows"][0]["views"] == 11
    handpost.record(cfg, "clip", "tiktok", remote_id="7123", by="alex")
    assert snapshots.list_snapshots(cfg, "clip")[0]["posted_by"] == "alex"
    with db.connect(cfg) as con:
        assert con.execute("PRAGMA user_version").fetchone()[0] == db.SCHEMA_VERSION
        assert con.execute("SELECT snapshot FROM retention WHERE snapshot='latest'").fetchall()


def test_version_2_database_from_main_migrates(tmp_path):
    cfg = setup(tmp_path)
    old_database(cfg, """
        CREATE TABLE stats (item_id TEXT NOT NULL, day TEXT NOT NULL, views INTEGER, avg_view_seconds REAL,
            avg_view_pct REAL, likes INTEGER, privacy TEXT, pulled_at TEXT, PRIMARY KEY (item_id, day));
        CREATE TABLE retention (item_id TEXT, day TEXT, ratio REAL, watch REAL, PRIMARY KEY (item_id, day, ratio));
        INSERT INTO stats (item_id, day, views) VALUES ('clip', '2026-12-21', 5), ('clip', '2026-12-22', 11);
        INSERT INTO retention VALUES ('clip', '2026-12-22', 0.5, 0.8);""", db.SCHEMA_V2)
    db.connect(cfg).close()
    check_migrated(cfg)


def test_version_2_database_from_the_stats_branch_migrates(tmp_path):
    cfg = setup(tmp_path)
    schema = [s for s in db.SCHEMA.split(";") if "EXISTS stats" in s or "EXISTS retention" in s]
    old_database(cfg, ";".join(schema) + """;
        INSERT INTO stats (item_id, platform, snapshot, views) VALUES ('clip', 'youtube', 'latest', 11);
        INSERT INTO retention VALUES ('clip', 'youtube', 'latest', 0.5, 0.8);""")
    db.connect(cfg).close()
    check_migrated(cfg)


def scheduled_pulls(cfg, monkeypatch, results=None):
    """Replace the network pulls; returns the list of platforms pulled. results: platform -> success."""
    calls = []
    for name in stats.PLATFORMS:
        monkeypatch.setattr(stats, f"pull_{name}", lambda c, stamp, times, name=name: (
            calls.append(name), (results or {}).get(name, True))[1])
    return calls


def test_scheduled_pull_runs_when_a_mark_passes_and_otherwise_daily(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T12:00:00Z"})
    calls = scheduled_pulls(cfg, monkeypatch)

    def run(day, hour, minute=7):
        calls.clear()
        assert stats.pull(cfg, datetime(2026, 12, day, hour, minute, tzinfo=timezone.utc), if_due=True)
        return list(calls)

    assert run(20, 20) == ["youtube", "instagram", "tiktok"]  # never pulled
    assert run(20, 21) == []
    assert run(21, 11) == []  # 23h old, last pull 15h ago
    assert run(21, 12) == ["instagram"]  # the 24h mark passed; the others are still fresh
    assert run(21, 13) == []  # still due (the fake stored nothing) but already tried
    assert run(21, 16) == ["youtube", "tiktok"]  # 20h since their last pull


def test_scheduled_pull_retries_failures_with_backoff(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    results = {"tiktok": False}
    calls = scheduled_pulls(cfg, monkeypatch, results)
    tried = []
    for hour in range(16):
        calls.clear()
        # the job starts a few seconds earlier each hour, as launchd's can
        stats.pull(cfg, datetime(2026, 12, 20, hour, 7, 30 - hour, tzinfo=timezone.utc), if_due=True)
        tried += [hour] if "tiktok" in calls else []
    assert tried == [0, 1, 3, 7, 15]
    results["tiktok"] = True
    stats.pull(cfg, datetime(2026, 12, 20, 16, tzinfo=timezone.utc))
    assert stats.read_pull_log(cfg)["tiktok"]["failures"] == 0


def test_scheduled_pull_stores_the_24h_snapshot_within_the_hour(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "instagram", {"id": "ig1", "at": "2026-12-20T12:00:00Z"})
    monkeypatch.setattr(publish, "instagram_creds", lambda: ("token", "user"))
    monkeypatch.setattr(stats, "instagram_insights", lambda media_id, token: {"views": 50, "privacy": "public"})
    for day, hour in [(20, 13), *[(21, h) for h in range(8, 16)]]:
        cli_when = datetime(2026, 12, day, hour, 7, tzinfo=timezone.utc)
        stats.pull(cfg, cli_when, if_due=True)
    row = stats.report(cfg, cli_when)["rows"][0]
    assert 24 <= row["snapshots"]["24h"]["age_hours"] < 25
    assert stats.due(cfg, cli_when) == []


def test_clip_keeps_its_youtube_account_after_the_draft_is_gone(tmp_path, monkeypatch):
    """Uploads from before the account was recorded, each with a different trace left behind."""
    cfg = setup(tmp_path)
    (cfg["memes_dir"] / "draft.md").write_text("")
    (cfg["work_dir"] / "memes" / "rendered").mkdir(parents=True)  # its items row says 'story'
    db.upsert_item(cfg, "kind", kind="meme")
    snapshots.set_provenance(cfg, "provenance", "hand")
    snapshots.capture(cfg, "snapshot", "youtube", result={"id": "yt", "account": "gta"})
    clips = ["draft", "rendered", "kind", "provenance", "snapshot"]
    for item_id in [*clips, "story", "leet-two-sum"]:
        db.record_upload(cfg, item_id, "youtube", {"id": f"yt-{item_id}", "privacy": "private"})
    logins = {}

    def client(c, account, interactive):
        def videos(**params):
            logins[account] = sorted(params["id"].split(","))
            return {"items": []}
        return SimpleNamespace(videos=lambda: endpoint(videos))

    monkeypatch.setattr(publish, "youtube_client", client)
    monkeypatch.setattr(publish, "youtube_analytics_client", lambda *a: None)
    stats.pull(cfg, platform="youtube")
    assert logins == {"gta": sorted(f"yt-{i}" for i in clips), "stories": ["yt-story"], "lc": ["yt-leet-two-sum"]}


def test_recorded_account_survives_losing_every_other_trace(tmp_path):
    cfg = setup(tmp_path)
    with publication.locked(cfg) as log:
        publication.record(cfg, log, "clip", "youtube", {"id": "yt1234", "privacy": "private", "account": "gta"})
    handpost.record(cfg, "clip", "youtube", remote_id="yt1234", at="2026-12-20T12:00:00Z")  # made public by hand
    (cfg["work_dir"] / "pipeline.db").unlink()
    assert publish.yt_account(cfg, "clip") == "gta"


def test_cli_passes_if_due(monkeypatch):
    seen = {}
    monkeypatch.setattr(stats, "pull", lambda cfg, **kwargs: seen.update(kwargs) or True)
    cli.main(["stats", "pull", "--if-due"])
    assert seen == {"platform": None, "if_due": True}


def tiktok_token(cfg, monkeypatch, scope):
    monkeypatch.setattr(publish, "tiktok_token", lambda c: "token")
    cfg["work_dir"].mkdir(exist_ok=True)
    config.write_json(cfg["work_dir"] / "tiktok_token.json", {"access_token": "token", "scope": scope})


def test_tiktok_pull_without_the_stats_permission_says_what_to_run(tmp_path, monkeypatch, capsys):
    cfg = setup(tmp_path)
    db.record_upload(cfg, "clip", "tiktok", {"id": "7123", "at": "2026-12-20T12:00:00Z"})
    tiktok_token(cfg, monkeypatch, "user.info.basic,video.upload,video.publish")
    monkeypatch.setattr(stats.requests, "post", lambda *a, **k: (_ for _ in ()).throw(AssertionError("no call")))
    assert stats.pull(cfg, platform="tiktok") is False
    assert "tiktok-auth --stats" in capsys.readouterr().out


def test_tiktok_pull_leaves_out_ids_that_would_fail_the_batch(tmp_path, monkeypatch, capsys):
    cfg = setup(tmp_path)
    for item_id, remote in (("good", "7123"), ("short", "ZMabc12")):
        handpost.record(cfg, item_id, "tiktok", remote_id=remote, at="2026-12-20T12:00:00Z")
    tiktok_token(cfg, monkeypatch, "user.info.basic,video.list,video.upload,video.publish")
    asked = []

    def post(url, json, headers, timeout):
        asked.append(json["filters"]["video_ids"])
        return SimpleNamespace(json=lambda: {"error": {"code": "ok"}, "data": {"videos": [
            {"id": "7123", "view_count": 900, "like_count": 5, "comment_count": 1, "share_count": 2,
             "create_time": 1797768000}]}})

    monkeypatch.setattr(stats.requests, "post", post)
    when = datetime(2026, 12, 21, 13, tzinfo=timezone.utc)
    stats.pull(cfg, when, platform="tiktok")
    assert asked == [["7123"]]
    assert "'ZMabc12' is not a video id" in capsys.readouterr().out
    rows = {row["item_id"]: row for row in stats.report(cfg, when)["rows"]}
    assert rows["good"]["views_24h"] == 900 and rows["short"].get("views") is None


def fake_channel(monkeypatch, videos):
    """A signed-in gta channel. videos: id -> (title, publishedAt), changeable between pulls; two per page."""
    monkeypatch.setattr(publish, "yt_token", lambda cfg, account: SimpleNamespace(exists=lambda: account == "gta"))

    def playlist(pageToken=None, **params):
        assert params["playlistId"] == "UU1"
        ids, start = list(videos), int(pageToken or 0)
        return {"items": [{"snippet": {"title": videos[i][0]}, "contentDetails": {"videoId": i}} for i in ids[start:start + 2]],
                **({"nextPageToken": str(start + 2)} if start + 2 < len(ids) else {})}

    def details(**params):
        return {"items": [{"id": i, "statistics": {"viewCount": "100"}, "status": {"privacyStatus": "public"},
                           "contentDetails": {"duration": "PT12S"},
                           "snippet": {"title": videos[i][0], "publishedAt": videos[i][1]}}
                          for i in params["id"].split(",") if i in videos]}

    def client(cfg, account, interactive):
        assert account == "gta"
        return SimpleNamespace(
            channels=lambda: endpoint(lambda **k: {"items": [{"contentDetails": {"relatedPlaylists": {"uploads": "UU1"}}}]}),
            playlistItems=lambda: endpoint(playlist), videos=lambda: endpoint(details))

    monkeypatch.setattr(publish, "youtube_client", client)
    monkeypatch.setattr(publish, "youtube_analytics_client", lambda *a: None)


def test_youtube_pull_covers_videos_posted_from_elsewhere(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    (cfg["work_dir"] / "memes" / "mine").mkdir(parents=True)
    db.record_upload(cfg, "mine", "youtube", {"id": "vid-mine", "privacy": "private"})
    videos = {"vid-mine": ("Mine", "2026-12-20T00:00:00Z"), "vid-old": ("Old one", "2026-12-01T00:00:00Z"),
              "vid-new": ("New one", "2026-12-19T22:00:00Z")}
    fake_channel(monkeypatch, videos)
    when = datetime(2026, 12, 21, 1, tzinfo=timezone.utc)
    assert stats.pull(cfg, when, platform="youtube")
    report = stats.report(cfg, when)
    rows = {row["item_id"]: row for row in report["rows"]}
    assert set(rows) == {"mine", "vid-old", "vid-new"}  # vid-mine is not listed twice
    assert {(row["account"], row["views"]) for row in rows.values()} == {("gta", 100)}
    assert rows["vid-old"]["youtube_title"] == "Old one" and rows["vid-old"]["kind"] == "meme"
    assert rows["vid-new"]["views_24h"] == 100
    # 20 days old when first seen: today's total isn't its 24h number, and it isn't owed one
    assert [rows["vid-old"][k] for k in ("views_24h", "views_72h", "views_7d")] == [None] * 3
    assert report["due"] == []

    del videos["vid-old"]
    stats.pull(cfg, when, platform="youtube")
    rows = {row["item_id"]: row for row in stats.report(cfg, when)["rows"]}
    assert rows["vid-old"]["privacy"] == "gone"


def test_linking_a_channel_video_moves_its_stats_to_the_item(tmp_path, monkeypatch):
    cfg = setup(tmp_path)
    fake_channel(monkeypatch, {"vid-new": ("New one", "2026-12-20T00:00:00Z")})
    stats.pull(cfg, datetime(2026, 12, 21, 1, tzinfo=timezone.utc), platform="youtube")
    (cfg["work_dir"] / "memes" / "clip").mkdir(parents=True)
    stats.link_manual(cfg, "clip", "youtube", "vid-new")
    later = datetime(2026, 12, 21, 9, tzinfo=timezone.utc)
    assert {row["item_id"] for row in stats.report(cfg, later)["rows"]} == {"clip"}
    stats.pull(cfg, later, platform="youtube")
    row, = stats.report(cfg, later)["rows"]
    assert row["item_id"] == "clip" and row["snapshots"]["24h"]["age_hours"] == 25  # kept from the first pull


def test_channel_listing_failure_still_pulls_recorded_uploads(tmp_path, monkeypatch, capsys):
    cfg = setup(tmp_path)
    (cfg["work_dir"] / "memes" / "mine").mkdir(parents=True)
    db.record_upload(cfg, "mine", "youtube", {"id": "vid-mine", "privacy": "private"})
    fake_channel(monkeypatch, {"vid-mine": ("Mine", "2026-12-20T00:00:00Z")})
    monkeypatch.setattr(stats, "channel_uploads", lambda yt: (_ for _ in ()).throw(RuntimeError("quota")))
    assert stats.pull(cfg, platform="youtube") is False
    assert "could not list channel uploads" in capsys.readouterr().out
    assert stats.report(cfg)["rows"][0]["views"] == 100


def test_deleted_instagram_post_is_gone_and_no_longer_due(tmp_path, monkeypatch, capsys):
    cfg = setup(tmp_path)
    for item_id in ("kept", "deleted"):
        db.record_upload(cfg, item_id, "instagram", {"id": f"ig-{item_id}", "at": "2026-12-20T12:00:00Z"})
    monkeypatch.setattr(publish, "instagram_creds", lambda: ("token", "user"))
    account = [{"id": "ig-kept"}, {"id": "ig-deleted"}]
    broken = set()

    def insights(media_id, token):
        if media_id in broken:
            raise RuntimeError("Instagram: Object does not exist")
        return {"views": 50, "privacy": "public"}

    monkeypatch.setattr(stats, "instagram_insights", insights)
    monkeypatch.setattr(stats, "_ig_get", lambda path, token, **params: {"data": account})
    assert stats.pull(cfg, datetime(2026, 12, 20, 13, tzinfo=timezone.utc), platform="instagram")

    # still on the account, so the error is something else
    broken.add("ig-deleted")
    later = datetime(2026, 12, 21, 13, tzinfo=timezone.utc)
    assert not stats.pull(cfg, later, platform="instagram")
    assert [row["item_id"] for row in stats.due(cfg, later)] == ["deleted"]

    # an empty list is no proof of deletion
    listed, account[:] = list(account), []
    assert not stats.pull(cfg, later, platform="instagram")

    account[:] = listed[:1]
    assert stats.pull(cfg, later, platform="instagram")
    assert "deleted: no longer on the account" in capsys.readouterr().out
    rows = {row["item_id"]: row for row in stats.report(cfg, later)["rows"]}
    assert (rows["deleted"]["privacy"], rows["deleted"]["views"]) == ("gone", 50)
    assert rows["kept"]["privacy"] == "public" and stats.due(cfg, later) == []
