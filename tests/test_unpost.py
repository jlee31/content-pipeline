"""Forgetting a post that was deleted on the platform, so the video can be uploaded again."""
import json
import sys
from contextlib import closing

import pytest

from storypipe import cli, config, db, handpost, publication, publish
from tests.test_handpost import review


def api_upload(cfg, item_id, platform, remote_id):
    with publication.locked(cfg) as log:
        publication.record(cfg, log, item_id, platform,
                           {"id": remote_id, "url": f"https://example.com/{remote_id}", "method": "api"})


def stats_row(cfg, item_id, platform):
    with closing(db.connect(cfg)) as con, con:
        con.execute("INSERT INTO stats (item_id, platform, snapshot, views) VALUES (?, ?, '24h', 5)",
                    (item_id, platform))
        con.execute("INSERT INTO retention (item_id, platform, snapshot, ratio, watch) VALUES (?, ?, '24h', 0.5, 0.4)",
                    (item_id, platform))


def test_a_deleted_youtube_upload_can_be_uploaded_again(tmp_path, monkeypatch):
    cfg = review(tmp_path)
    api_upload(cfg, "vid", "youtube", "old1")
    api_upload(cfg, "vid", "tiktok", "tt1")
    stats_row(cfg, "vid", "youtube")
    stats_row(cfg, "vid", "tiktok")
    calls = []
    monkeypatch.setattr(publish, "upload_youtube", lambda cfg, item_id, at=None: calls.append(item_id) or
                        {"id": "new1", "url": "https://youtu.be/new1", "privacy": "private"})

    publish.run(cfg, ["vid"], yt=True, tt=False, ig=False)
    assert calls == []  # still on record: skipped

    forgotten = handpost.forget(cfg, "vid", "youtube")
    assert forgotten["id"] == "old1"
    log = publication.read(cfg)
    assert "youtube" not in log["vid"] and log["vid"]["tiktok"]["id"] == "tt1"
    assert [u["platform"] for u in db.uploads(cfg, "vid")] == ["tiktok"]
    with db.reader(cfg) as con:
        assert [r[0] for r in con.execute("SELECT platform FROM stats WHERE item_id='vid'")] == ["tiktok"]
        assert [r[0] for r in con.execute("SELECT platform FROM retention WHERE item_id='vid'")] == ["tiktok"]

    publish.run(cfg, ["vid"], yt=True, tt=False, ig=False)
    assert calls == ["vid"]
    assert publication.read(cfg)["vid"]["youtube"]["id"] == "new1"


def test_forgetting_a_finished_post_takes_it_out_of_posted(tmp_path):
    cfg = review(tmp_path)
    handpost.record(cfg, "vid", platform="youtube", url="https://youtu.be/aaa111")
    handpost.record(cfg, "vid", platform="tiktok", remote_id="t1")
    handpost.record(cfg, "vid", platform="instagram", url="https://www.instagram.com/reel/ig1/")
    assert "vid" in config.posted(cfg)

    handpost.forget(cfg, "vid", "youtube")
    assert "vid" not in config.posted(cfg)
    assert [i["status"] for i in db.items(cfg) if i["id"] == "vid"] != ["posted"]
    tracking = json.loads((cfg["work_dir"] / "post-tracking.json").read_text())
    assert tracking["items"]["vid"]["missing"] == ["youtube"]


def test_nothing_on_record_is_an_error(tmp_path):
    cfg = review(tmp_path)
    with pytest.raises(SystemExit, match="no youtube upload on record"):
        handpost.forget(cfg, "vid", "youtube")


def test_cli_unpost(tmp_path, monkeypatch, capsys):
    cfg = review(tmp_path)
    api_upload(cfg, "vid", "youtube", "old1")
    monkeypatch.setattr(config, "load", lambda: cfg)
    monkeypatch.setattr(sys, "argv", ["storypipe", "unpost", "vid", "--platform", "yt"])
    cli.main()
    assert "forgot vid youtube" in capsys.readouterr().out
    assert db.uploads(cfg, "vid") == []
