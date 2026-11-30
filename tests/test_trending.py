import time

from storypipe import trending


def test_merge_tags_appends_up_to_cap_without_duplicates():
    static = "#gta6 #gta #gtavi #gaming #fyp"
    extra = ["#GTA6", "#funny", "#fail", "#gaming", "#police", "#chase", "#viral", "#meme", "#clip", "#epic"]
    merged = trending.merge_tags(static, extra, cap=8)
    tags = merged.split()
    assert tags[:5] == static.split()  # static tags always kept, in order
    assert len(tags) == 5 + 8  # cap adds up to 8 MORE, on top of the static ones
    assert "#GTA6" not in tags  # deduped case-insensitively against the static #gta6


def test_merge_tags_returns_static_unchanged_when_no_extra():
    assert trending.merge_tags("#gta6 #gta", [], cap=8) == "#gta6 #gta"


def test_youtube_trending_caches_and_extracts_hashtags(tmp_path):
    cfg = {"work_dir": tmp_path}

    class FakeSearch:
        def list(self, **kw):
            self.kw = kw
            return self

        def execute(self):
            return {"items": [
                {"snippet": {"title": "GTA 6 #funny #fail moment", "description": "so #epic #funny"}},
                {"snippet": {"title": "another #fail clip", "description": ""}},
            ]}

    class FakeClient:
        def search(self):
            return FakeSearch()

    tags = trending.youtube_trending(cfg, "gta", client=FakeClient())
    assert tags[0] == "#funny" and "#fail" in tags and "#epic" in tags

    # second call within the TTL hits the cache, not the client
    def boom(*a, **k):
        raise AssertionError("should not call the API again within the cache TTL")
    broken_client = type("B", (), {"search": boom})()
    assert trending.youtube_trending(cfg, "gta", client=broken_client) == tags


def test_youtube_trending_falls_back_to_cache_on_api_error(tmp_path):
    cfg = {"work_dir": tmp_path}
    path = trending._cache_path(cfg, "gta")
    path.parent.mkdir(parents=True)
    from storypipe.config import write_json
    write_json(path, {"fetched": 0, "hashtags": ["#stale"]})  # expired (fetched=0)

    def boom(*a, **k):
        raise RuntimeError("quota exceeded")
    broken_client = type("B", (), {"search": boom})()
    assert trending.youtube_trending(cfg, "gta", client=broken_client) == ["#stale"]


def test_youtube_trending_empty_without_cache_on_api_error(tmp_path):
    cfg = {"work_dir": tmp_path}

    def boom(*a, **k):
        raise RuntimeError("no network")
    broken_client = type("B", (), {"search": boom})()
    assert trending.youtube_trending(cfg, "gta", client=broken_client) == []


def test_manual_context_and_staleness(tmp_path, monkeypatch):
    monkeypatch.setattr(trending, "MANUAL_PATH", tmp_path / "manual.md")
    assert trending.manual_context() is None
    assert trending.manual_is_stale() is True

    trending.MANUAL_PATH.write_text("trending sound: XYZ\n")
    assert trending.manual_context() == "trending sound: XYZ"
    assert trending.manual_is_stale() is False

    old = time.time() - 8 * 24 * 3600
    import os
    os.utime(trending.MANUAL_PATH, (old, old))
    assert trending.manual_is_stale() is True


def test_remind_if_stale_prints_when_stale(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(trending, "MANUAL_PATH", tmp_path / "manual.md")
    trending.remind_if_stale()
    assert "trending/manual.md" in capsys.readouterr().out

    trending.MANUAL_PATH.write_text("fresh\n")
    capsys.readouterr()
    trending.remind_if_stale()
    assert capsys.readouterr().out == ""


def test_youtube_trending_never_raises_when_youtube_isnt_set_up(tmp_path, monkeypatch):
    from storypipe import publish, trending
    seen = {}

    def no_login(cfg, account="stories", interactive=True):
        seen.update(account=account, interactive=interactive)
        raise SystemExit("YouTube: no saved login")

    monkeypatch.setattr(publish, "youtube_client", no_login)
    assert trending.youtube_trending({"work_dir": tmp_path}, "gta") == []
    assert seen == {"account": "gta", "interactive": False}
