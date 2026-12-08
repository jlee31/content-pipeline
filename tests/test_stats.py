import sys
from datetime import datetime, timezone
from types import SimpleNamespace

from storypipe import cli, config, db, publication, publish, stats


def setup(tmp_path):
    cfg = {**config.load(), "work_dir": tmp_path / "work", "scripts_dir": tmp_path / "scripts",
           "review_dir": tmp_path / "review",
           "memes_dir": tmp_path / "memes", "posted_file": tmp_path / "posted.txt"}
    for key in ("scripts_dir", "memes_dir", "review_dir"):
        cfg[key].mkdir()
    return cfg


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
    assert by_id["50"]["privacy"] == "gone"
    assert data["groups"]["kind"][0]["n"] == 1
    with db.connect(cfg) as con:
        assert con.execute("SELECT COUNT(*) FROM stats").fetchone()[0] == 51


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
    forbidden, fresh = stats.report(cfg)["rows"]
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
