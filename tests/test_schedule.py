from datetime import datetime, timezone
from types import SimpleNamespace

from storypipe import config, db, publish, schedule

CFG = config.load()


def mk(tmp_path, n=1, kind="story", first=0):
    (tmp_path / "work").mkdir(exist_ok=True)
    (tmp_path / "review").mkdir(exist_ok=True)
    cfg = {**CFG, "work_dir": tmp_path / "work", "review_dir": tmp_path / "review",
           "posted_file": tmp_path / "posted.txt",
           "publish": {**CFG.get("publish", {}), "daily_cap": 10, "window": ["09:00", "21:00"]}}
    ids = []
    for i in range(first, first + n):
        iid = f"{kind}-{i}"
        (cfg["review_dir"] / f"{iid}.mp4").touch()
        db.upsert_item(cfg, iid, kind=kind)
        db.set_status(cfg, iid, "rendered")
        ids.append(iid)
    return cfg, ids


def fake_upload(calls):
    def upload_youtube(cfg, item_id, publish_at=None):
        calls.append((item_id, publish_at))
        return {"id": f"y-{item_id}", "url": f"https://youtu.be/y-{item_id}", "privacy": "private",
                "publish_at": publish_at}
    return upload_youtube


def test_schedules_all_under_cap_with_spaced_slots(tmp_path, monkeypatch):
    cfg, ids = mk(tmp_path, n=3)
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    fixed_now = datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(schedule, "now", lambda: fixed_now)

    scheduled = schedule.run(cfg)

    assert [i for i, _ in scheduled] == ids
    assert [c[0] for c in calls] == ids
    times = [c[1] for c in calls]
    assert times[0] == "2026-11-27T09:00:00Z"
    assert times[1] == "2026-11-27T10:12:00Z"  # 09:00 + 1 * (12h/10)
    assert times[2] == "2026-11-27T11:24:00Z"
    assert {r["status"] for r in db.items(cfg)} == {"scheduled"}


def test_never_exceeds_daily_cap_in_one_run_and_rolls_to_tomorrow(tmp_path, monkeypatch):
    cfg, ids = mk(tmp_path, n=12)
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    fixed_now = datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(schedule, "now", lambda: fixed_now)

    scheduled = schedule.run(cfg)

    assert len(scheduled) == 12
    today = [at for _, at in scheduled if at.startswith("2026-11-27")]
    tomorrow = [at for _, at in scheduled if at.startswith("2026-11-28")]
    assert len(today) == 10 and len(tomorrow) == 2
    assert tomorrow[0] == "2026-11-28T09:00:00Z"
    assert tomorrow[1] == "2026-11-28T10:12:00Z"


def test_second_invocation_does_not_exceed_cap_for_the_same_day(tmp_path, monkeypatch):
    cfg, ids = mk(tmp_path, n=8)
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    fixed_now = datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc)
    monkeypatch.setattr(schedule, "now", lambda: fixed_now)
    schedule.run(cfg)  # fills 8/10 of today

    cfg2, more_ids = mk(tmp_path, n=5, kind="story", first=8)  # 5 more rendered stories arrive later
    scheduled2 = schedule.run(cfg2)

    today2 = [at for _, at in scheduled2 if at.startswith("2026-11-27")]
    tomorrow2 = [at for _, at in scheduled2 if at.startswith("2026-11-28")]
    assert len(today2) == 2  # only 2 slots were left today (8 already used by the first run)
    assert len(tomorrow2) == 3


def test_only_story_kind_is_touched(tmp_path, monkeypatch):
    cfg, story_ids = mk(tmp_path, n=1, kind="story")
    cfg, meme_ids = mk(tmp_path, n=1, kind="meme")
    cfg, leet_ids = mk(tmp_path, n=1, kind="leet")
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    monkeypatch.setattr(schedule, "now", lambda: datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc))

    scheduled = schedule.run(cfg)

    assert [i for i, _ in scheduled] == story_ids
    assert {r["id"] for r in db.items(cfg, status="rendered")} == set(meme_ids) | set(leet_ids)


def test_tiktok_is_never_called(tmp_path, monkeypatch):
    cfg, ids = mk(tmp_path, n=1)
    monkeypatch.setattr(publish, "upload_youtube", fake_upload([]))

    def boom(*a, **k):
        raise AssertionError("tiktok must stay manual")
    monkeypatch.setattr(publish, "upload_tiktok", boom)
    monkeypatch.setattr(schedule, "now", lambda: datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc))

    schedule.run(cfg)  # would raise if upload_tiktok were ever called


def test_review_files_are_not_touched(tmp_path, monkeypatch):
    cfg, ids = mk(tmp_path, n=1)
    (cfg["review_dir"] / f"{ids[0]}.mp4").write_bytes(b"x")
    monkeypatch.setattr(publish, "upload_youtube", fake_upload([]))
    monkeypatch.setattr(schedule, "now", lambda: datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc))

    schedule.run(cfg)

    assert (cfg["review_dir"] / f"{ids[0]}.mp4").exists()  # scheduler never marks posted / deletes review/
    assert not cfg["posted_file"].exists()


def test_skips_slots_that_already_passed_today(tmp_path, monkeypatch):
    cfg, ids = mk(tmp_path, n=2)
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    monkeypatch.setattr(schedule, "now", lambda: datetime(2026, 11, 27, 18, 0, tzinfo=timezone.utc))
    times = [at for _, at in schedule.run(cfg)]
    assert times == ["2026-11-27T18:36:00Z", "2026-11-27T19:48:00Z"]  # 09:00..17:24 already passed


def test_never_reuploads_a_story_already_on_youtube(tmp_path, monkeypatch):
    cfg, ids = mk(tmp_path, n=1)
    config.write_json(cfg["work_dir"] / "published.json", {ids[0]: {"youtube": {"id": "y", "publish_at": ""}}})
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    monkeypatch.setattr(schedule, "now", lambda: datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc))
    assert schedule.run(cfg) == [] and calls == []
    assert db.items(cfg)[0]["status"] == "scheduled"


def test_scheduler_skips_missing_media_and_picks_up_file_only_render(tmp_path, monkeypatch, capsys):
    cfg, (missing, uploaded) = mk(tmp_path, n=2)
    (cfg["review_dir"] / f"{missing}.mp4").unlink()
    db.record_upload(cfg, uploaded, "youtube", {"id": "existing", "publish_at": "2026-11-27T09:00:00Z"})
    (cfg["review_dir"] / "file-only.mp4").touch()
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    monkeypatch.setattr(schedule, "now", lambda: datetime(2026, 11, 27, 6, 0, tzinfo=timezone.utc))

    assert schedule.run(cfg) == [("file-only", "2026-11-27T10:12:00Z")]
    assert [item_id for item_id, _ in calls] == ["file-only"]
    warnings = capsys.readouterr().err
    assert f"{missing}.mp4" in warnings
    assert uploaded in warnings and "published.json" in warnings
    assert {row["id"] for row in db.items(cfg, "scheduled")} == {"file-only", uploaded}


def test_scheduler_queries_legacy_upload_date_and_skips_occupied_slot(tmp_path, monkeypatch):
    cfg, (old, new) = mk(tmp_path, n=2)
    db.record_upload(cfg, old, "youtube", {"id": "old-remote"})
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", fake_upload(calls))
    monkeypatch.setattr(schedule, "now", lambda: datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc))

    def lookup(**params):
        assert params["id"] == "old-remote"
        return SimpleNamespace(execute=lambda: {"items": [
            {"id": "old-remote", "status": {"privacyStatus": "private", "publishAt": "2026-11-27T10:12:00Z"}}]})

    monkeypatch.setattr(publish, "youtube_client", lambda *a, **k: SimpleNamespace(
        videos=lambda: SimpleNamespace(list=lookup)))
    assert schedule.run(cfg) == [(new, "2026-11-27T11:24:00Z")]
    assert db.uploads(cfg, old)[0]["publish_at"] == "2026-11-27T10:12:00Z"
    assert len(calls) == 1
