import json
import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest

from storypipe import config, publish

REAL_TOKEN_DIR = publish.token_dir  # saved before conftest swaps it out per test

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


def test_multipart_caption_keeps_distinct_part_after_youtube_truncation(tmp_path):
    from storypipe import render

    title = "A very long story title " * 6
    titles = []
    for part in ("1/2", "2/2"):
        caption = render.post_text(CFG, {"title": title.strip(), "part": part, "subreddit": None, "url": None}, None)
        cfg = review(tmp_path, "vid", caption)
        titles.append(publish.metadata(cfg, "vid")["title"])
    assert titles[0].endswith("(Part 1) #Shorts")
    assert titles[1].endswith("(Part 2) #Shorts")
    assert max(map(len, titles)) <= 100


def test_code_from_redirect_url():
    assert publish.code_from("https://example.com/cb?code=abc123&scopes=x&state=1") == "abc123"
    assert publish.code_from("  abc123 ") == "abc123"


def test_run_records_results_and_marks_posted(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "Title\n\n#reddit\n")
    cfg["work_dir"].mkdir()
    monkeypatch.setattr(publish, "upload_youtube", lambda c, i, at=None: {"id": "y1", "url": "https://youtu.be/y1"})
    monkeypatch.setattr(publish, "upload_tiktok", lambda c, i: {"publish_id": "t1", "status": "SEND_TO_USER_INBOX"})
    monkeypatch.setattr(publish, "upload_instagram", lambda c, i, g=None: {"id": "i1", "url": "https://instagram.com/reel/i1"})

    out = publish.run(cfg, ["vid", "missing"])
    log = json.loads((cfg["work_dir"] / "published.json").read_text())
    assert log["vid"]["youtube"]["url"] == "https://youtu.be/y1"
    assert log["vid"]["tiktok"]["status"] == "SEND_TO_USER_INBOX"
    assert log["vid"]["instagram"]["url"] == "https://instagram.com/reel/i1"
    assert "vid" in cfg["posted_file"].read_text()
    assert not (cfg["review_dir"] / "vid.mp4").exists()
    assert any("MISSING" in line and "missing" in line for line in out)


def test_run_keeps_review_when_a_platform_fails(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "Title\n\n#reddit\n")
    cfg["work_dir"].mkdir()
    monkeypatch.setattr(publish, "upload_youtube", lambda c, i, at=None: {"id": "y1", "url": "https://youtu.be/y1"})
    monkeypatch.setattr(publish, "upload_instagram", lambda c, i, g=None: {"id": "i1", "url": "https://instagram.com/reel/i1"})

    def boom(c, i):
        raise SystemExit("TikTok: no token")
    monkeypatch.setattr(publish, "upload_tiktok", boom)

    publish.run(cfg, ["vid"])
    assert (cfg["review_dir"] / "vid.mp4").exists()
    assert not cfg["posted_file"].exists()
    # a retry skips YouTube (already done) and only needs TikTok
    monkeypatch.setattr(publish, "upload_tiktok", lambda c, i: {"publish_id": "t1", "status": "PUBLISH_COMPLETE"})
    out = publish.run(cfg, ["vid"])
    assert "vid" in cfg["posted_file"].read_text()
    # the skip is reported, not silent: an empty summary looked like a successful upload
    assert any("skip" in line and "youtube" in line and "https://youtu.be/y1" in line for line in out)


def test_separate_posts_keep_review_until_all_platforms_succeed(tmp_path, monkeypatch):
    monkeypatch.setenv("IG_USER_ID", "test-account")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "test-token")
    cfg = review(tmp_path, "vid", "Title\n")
    cfg["work_dir"].mkdir()
    calls = []

    def youtube(cfg, item_id, publish_at=None):
        calls.append("youtube")
        return {"id": "y1"}

    def tiktok(cfg, item_id):
        calls.append("tiktok")
        return {"publish_id": "t1"}

    def instagram(cfg, item_id, get_url=None):
        calls.append("instagram")
        return {"id": "i1"}

    monkeypatch.setattr(publish, "upload_youtube", youtube)
    monkeypatch.setattr(publish, "upload_tiktok", tiktok)
    monkeypatch.setattr(publish, "upload_instagram", instagram)

    # storydesk posts one platform per button click, each with keep_review_until_both
    publish.run(cfg, ["vid"], yt=False, ig=False, keep_review_until_both=True)
    publish.run(cfg, ["vid"], tt=False, ig=False, keep_review_until_both=True)
    assert calls == ["tiktok", "youtube"]
    assert (cfg["review_dir"] / "vid.mp4").exists()  # still waiting on instagram
    assert not cfg["posted_file"].exists()

    publish.run(cfg, ["vid"], yt=False, tt=False, keep_review_until_both=True)
    assert calls == ["tiktok", "youtube", "instagram"]
    assert not (cfg["review_dir"] / "vid.mp4").exists()
    assert "vid" in cfg["posted_file"].read_text()


class FakeCreds:
    def __init__(self, valid=False, refresh_token="r", fail=None):
        self.valid, self.refresh_token, self.fail = valid, refresh_token, fail

    def refresh(self, request):
        if self.fail:
            raise self.fail
        self.valid = True

    def to_json(self):
        return '{"token": "NEWTOK"}'

    def has_scopes(self, scopes):
        return True


def yt_setup(tmp_path, monkeypatch, creds=None, secret=True, token=True):
    from google.oauth2.credentials import Credentials
    (tmp_path / "work").mkdir()
    sec = tmp_path / "secret.json"
    if secret:
        sec.write_text("{}")
    monkeypatch.setattr(publish, "yt_secret", lambda: sec)
    cfg = {**CFG, "work_dir": tmp_path / "work"}
    if token:
        publish.yt_token(cfg, "gta").write_text('{"token": "old"}')
    monkeypatch.setattr(Credentials, "from_authorized_user_file", classmethod(lambda cls, *a: creds))
    return cfg


def test_youtube_status_missing_secret(tmp_path, monkeypatch):
    cfg = yt_setup(tmp_path, monkeypatch, secret=False)
    assert publish.youtube_account_status(cfg, "gta")["status"] == "unknown"


def test_youtube_status_missing_token(tmp_path, monkeypatch):
    cfg = yt_setup(tmp_path, monkeypatch, token=False)
    assert publish.youtube_account_status(cfg, "gta") == {"account": "gta", "status": "signin", "message": "not signed in yet"}


def test_youtube_status_valid(tmp_path, monkeypatch):
    cfg = yt_setup(tmp_path, monkeypatch, FakeCreds(valid=True))
    assert publish.youtube_account_status(cfg, "gta")["status"] == "connected"
    assert "old" in publish.yt_token(cfg, "gta").read_text()  # untouched


def test_legacy_youtube_token_keeps_data_access_but_needs_analytics_consent(tmp_path, monkeypatch):
    import pytest
    import googleapiclient.discovery
    creds = FakeCreds(valid=True)
    creds.has_scopes = lambda scopes: False
    cfg = yt_setup(tmp_path, monkeypatch, creds)
    monkeypatch.setattr(googleapiclient.discovery, "build", lambda name, version, **kw: (name, version))
    assert publish.youtube_client(cfg, "gta", interactive=False) == ("youtube", "v3")
    status = publish.youtube_account_status(cfg, "gta")
    assert status["status"] == "connected" and "analytics" in status["message"].lower()
    with pytest.raises(SystemExit, match="analytics"):
        publish.youtube_analytics_client(cfg, "gta")


def test_youtube_status_refreshes_and_saves(tmp_path, monkeypatch):
    cfg = yt_setup(tmp_path, monkeypatch, FakeCreds())
    s = publish.youtube_account_status(cfg, "gta")
    assert s["status"] == "connected" and "refreshed" in s["message"]
    assert "NEWTOK" in publish.yt_token(cfg, "gta").read_text()
    assert set(s) == {"account", "status", "message"} and "NEWTOK" not in json.dumps(s)


def test_youtube_status_revoked(tmp_path, monkeypatch):
    from google.auth.exceptions import RefreshError
    cfg = yt_setup(tmp_path, monkeypatch, FakeCreds(fail=RefreshError("invalid_grant: secret-ish detail")))
    s = publish.youtube_account_status(cfg, "gta")
    assert s["status"] == "signin" and "secret-ish" not in s["message"]
    assert "old" in publish.yt_token(cfg, "gta").read_text()


def test_youtube_status_network_error_and_no_refresh_token(tmp_path, monkeypatch):
    cfg = yt_setup(tmp_path, monkeypatch, FakeCreds(fail=ConnectionError("down")))
    assert publish.youtube_account_status(cfg, "gta")["status"] == "unknown"
    cfg = {**cfg}
    import google.oauth2.credentials as gc
    monkeypatch.setattr(gc.Credentials, "from_authorized_user_file", classmethod(lambda cls, *a: FakeCreds(refresh_token=None)))
    assert publish.youtube_account_status(cfg, "gta")["status"] == "expired"


def test_youtube_status_rejects_unknown_account():
    import pytest
    with pytest.raises(ValueError):
        publish.youtube_account_status(CFG, "../x")


def test_upload_limit_error_is_explained(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "Title\n\n#reddit\n")
    cfg["work_dir"].mkdir()

    def refuse(c, i, at=None):
        raise RuntimeError("<HttpError 400 ... 'reason': 'uploadLimitExceeded'}]>")
    monkeypatch.setattr(publish, "upload_youtube", refuse)
    summary = publish.run(cfg, ["vid"], yt=True, tt=False, ig=False)
    assert any("FAIL" in l and "daily upload limit" in l for l in summary)
    assert (cfg["review_dir"] / "vid.mp4").exists()


# ---- Instagram -------------------------------------------------------------------------------------------

def test_ig_caption_drops_shorts_and_caps_hashtags():
    meta = {"post_title": "My wild clip #Shorts", "tags": [f"t{n}" for n in range(40)]}
    cap = publish.ig_caption(meta)
    assert "#Shorts" not in cap and cap.startswith("My wild clip ")
    assert cap.count("#") == 30  # Instagram's per-post hashtag limit


class FakeResp:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeRequests:
    """Returns canned JSON per URL substring, in call order, recording what was sent."""
    def __init__(self, by_url):
        self.by_url, self.calls = by_url, []

    def _match(self, url):
        for key, payload in self.by_url.items():
            if key in url:
                return FakeResp(payload)
        raise AssertionError(f"unexpected URL {url}")

    def post(self, url, **kw):
        self.calls.append(("POST", url, kw))
        return self._match(url)

    def get(self, url, **kw):
        self.calls.append(("GET", url, kw))
        return self._match(url)


def test_upload_instagram_creates_publishes_and_returns_permalink(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "A clean crash\n\n#gta6 #fail\n")
    monkeypatch.setattr(publish, "instagram_creds", lambda: ("TOK", "42"))
    fake = FakeRequests({"/media_publish": {"id": "MEDIA9"},
                         "42/media": {"id": "CREATION1", "uri": "https://rupload.facebook.com/ig-api-upload/v22.0/CREATION1"},
                         "rupload.facebook.com": {"success": True},
                         "CREATION1": {"status_code": "FINISHED"},
                         "MEDIA9": {"permalink": "https://www.instagram.com/reel/MEDIA9/"}})
    monkeypatch.setattr(publish, "requests", fake)

    out = publish.upload_instagram(cfg, "vid")
    assert out == {"id": "MEDIA9", "url": "https://www.instagram.com/reel/MEDIA9/", "status": "PUBLISH_COMPLETE"}
    media = next(c for c in fake.calls if c[1].endswith("42/media"))
    assert media[2]["data"]["media_type"] == "REELS"
    assert media[2]["data"]["upload_type"] == "resumable"
    assert "video_url" not in media[2]["data"]
    uploaded = next(c for c in fake.calls if "rupload.facebook.com" in c[1])
    assert uploaded[2]["headers"]["Authorization"] == "OAuth TOK"
    assert uploaded[2]["headers"]["file_size"] == "10"


def test_upload_instagram_raises_on_container_error(tmp_path, monkeypatch):
    import pytest
    cfg = review(tmp_path, "vid", "Title\n\n#gta6\n")
    monkeypatch.setattr(publish, "instagram_creds", lambda: ("TOK", "42"))
    monkeypatch.setattr(publish, "requests", FakeRequests({
        "42/media": {"id": "C1", "uri": "https://rupload.facebook.com/ig-api-upload/v22.0/C1"},
        "rupload.facebook.com": {"success": True},
        "C1": {"status_code": "ERROR", "status": "transcode failed"}}))
    with pytest.raises(SystemExit, match="ERROR"):
        publish.upload_instagram(cfg, "vid")


def test_instagram_status_signin_and_connected(monkeypatch):
    monkeypatch.delenv("IG_USER_ID", raising=False)
    monkeypatch.delenv("IG_ACCESS_TOKEN", raising=False)
    assert publish.instagram_account_status()["status"] == "signin"

    monkeypatch.setenv("IG_USER_ID", "42")
    monkeypatch.setenv("IG_ACCESS_TOKEN", "SECRET_TOKEN")
    monkeypatch.setattr(publish, "requests", FakeRequests({"42": {"username": "his_her_gta6"}}))
    s = publish.instagram_account_status()
    assert s["status"] == "connected" and "his_her_gta6" in s["message"]
    assert "SECRET_TOKEN" not in json.dumps(s)  # never leak the token

    monkeypatch.setattr(publish, "requests", FakeRequests({"42": {"error": {"message": "bad token"}}}))
    assert publish.instagram_account_status()["status"] == "signin"


# ---- TikTok direct ---------------------------------------------------------------------------------------

def with_tiktok_privacy(cfg, privacy):
    """Pin publish.tiktok.privacy so the test doesn't depend on the live config.yaml value."""
    pub = cfg.get("publish") or {}
    return {**cfg, "publish": {**pub, "tiktok": {**(pub.get("tiktok") or {}), "privacy": privacy}}}


def test_tiktok_direct_post_info_honors_toggles(tmp_path):
    cfg = with_tiktok_privacy(review(tmp_path, "vid", "A clean crash\n\n#gta6 #fail\n"), "PUBLIC_TO_EVERYONE")
    info = {"privacy_level_options": ["PUBLIC_TO_EVERYONE", "SELF_ONLY"],
            "comment_disabled": True, "duet_disabled": False, "stitch_disabled": True}
    post = publish._tiktok_direct_post_info(cfg, "vid", info)
    assert post["privacy_level"] == "PUBLIC_TO_EVERYONE"
    assert post["disable_comment"] is True and post["disable_stitch"] is True and post["disable_duet"] is False


def test_tiktok_direct_rejects_disallowed_privacy(tmp_path):
    import pytest
    cfg = with_tiktok_privacy(review(tmp_path, "vid", "Title\n\n#gta6\n"), "PUBLIC_TO_EVERYONE")
    info = {"privacy_level_options": ["SELF_ONLY"]}  # account forbids the public level config asks for
    with pytest.raises(SystemExit, match="SELF_ONLY"):
        publish._tiktok_direct_post_info(cfg, "vid", info)


def test_tiktok_privacy_defaults_to_self_only_without_config():
    """#23.4: if config.yaml loses publish.tiktok.privacy (e.g. a merge conflict), the code default must
    still be private, not public."""
    assert publish.settings({})["tiktok"]["privacy"] == "SELF_ONLY"
    assert publish.settings({"publish": {"tiktok": {"mode": "direct"}}})["tiktok"]["privacy"] == "SELF_ONLY"


# ---- #23.1: platform defaults ----------------------------------------------------------------------------

def _run_upload(monkeypatch, *argv):
    """Run `python -m storypipe upload ...` with publish.run stubbed; return the yt/tt/ig flags it got."""
    import sys

    from storypipe import cli
    captured = {}

    def fake_run(cfg, ids, yt=True, tt=True, ig=True, publish_at=None, keep_review_until_both=False):
        captured.update(ids=ids, yt=yt, tt=tt, ig=ig)
        return []

    monkeypatch.setattr(cli.publish, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["storypipe", "upload", *argv])
    cli.main()
    return captured


def test_plain_upload_posts_youtube_and_tiktok_not_instagram(monkeypatch):
    """#23.1: a no-flag `upload <id>` must not publish a public Instagram Reel."""
    assert _run_upload(monkeypatch, "vid") == {"ids": ["vid"], "yt": True, "tt": True, "ig": False}


def test_upload_ig_flag_posts_instagram_only(monkeypatch):
    assert _run_upload(monkeypatch, "vid", "--ig") == {"ids": ["vid"], "yt": False, "tt": False, "ig": True}


def test_upload_yt_and_ig_together(monkeypatch):
    assert _run_upload(monkeypatch, "vid", "--yt", "--ig") == {"ids": ["vid"], "yt": True, "tt": False, "ig": True}


# ---- #23.3: the access token never lands in the URL or logs -----------------------------------------------

def test_upload_instagram_sends_token_in_header_not_query(tmp_path, monkeypatch):
    cfg = review(tmp_path, "vid", "A clean crash\n\n#gta6 #fail\n")
    monkeypatch.setattr(publish, "instagram_creds", lambda: ("TOK", "42"))
    fake = FakeRequests({"/media_publish": {"id": "MEDIA9"},
                         "42/media": {"id": "CREATION1", "uri": "https://rupload.facebook.com/ig-api-upload/v22.0/CREATION1"},
                         "rupload.facebook.com": {"success": True},
                         "CREATION1": {"status_code": "FINISHED"}, "MEDIA9": {"permalink": "p"}})
    monkeypatch.setattr(publish, "requests", fake)

    publish.upload_instagram(cfg, "vid")
    assert fake.calls
    for method, url, kw in fake.calls:
        auth = kw.get("headers", {}).get("Authorization", "")
        assert auth in ("Bearer TOK", "OAuth TOK")
        assert "access_token" not in kw.get("params", {})
        data = kw.get("data")
        assert not isinstance(data, dict) or "access_token" not in data


def test_explain_redacts_access_token():
    """#23.3: even if a token slips into an error's text (a URL in a connection error), it's redacted."""
    e = RuntimeError("HTTPSConnectionPool: GET /42?fields=username&access_token=SECRET123 failed")
    out = publish.explain(e)
    assert "SECRET123" not in out and "access_token=REDACTED" in out


# ---- #23.5: cleanup doesn't require Instagram when it's not configured -------------------------------------

def test_keep_review_marks_posted_without_instagram_when_unconfigured(tmp_path, monkeypatch):
    """Review files stay until every intended platform is recorded, including Instagram."""
    monkeypatch.delenv("IG_USER_ID", raising=False)
    monkeypatch.delenv("IG_ACCESS_TOKEN", raising=False)
    cfg = review(tmp_path, "vid", "Title\n")
    cfg["work_dir"].mkdir()
    monkeypatch.setattr(publish, "upload_youtube", lambda c, i, at=None: {"id": "y1"})
    monkeypatch.setattr(publish, "upload_tiktok", lambda c, i: {"publish_id": "t1"})
    monkeypatch.setattr(publish, "upload_instagram", lambda c, i, g=None: {"id": "i1"})

    publish.run(cfg, ["vid"], tt=False, ig=False, keep_review_until_both=True)  # YouTube button
    assert (cfg["review_dir"] / "vid.mp4").exists()  # still waiting on TikTok
    assert not cfg["posted_file"].exists()

    publish.run(cfg, ["vid"], yt=False, ig=False, keep_review_until_both=True)  # TikTok button
    assert (cfg["review_dir"] / "vid.mp4").exists()  # Instagram is still intended
    assert not cfg["posted_file"].exists()

    publish.run(cfg, ["vid"], yt=False, tt=False, keep_review_until_both=True)  # Instagram button
    assert "vid" in cfg["posted_file"].read_text()
    assert not (cfg["review_dir"] / "vid.mp4").exists()


def tiktok_login(tmp_path, monkeypatch, scope, stats):
    """Run tiktok-auth with TikTok granting `scope`. Returns the scopes it asked for."""
    for key in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"):
        monkeypatch.setenv(key, "https://example.com/tiktok")
    opened = []
    monkeypatch.setattr(publish.webbrowser, "open", opened.append)
    monkeypatch.setattr("builtins.input", lambda prompt: "https://example.com/tiktok?code=abc")
    monkeypatch.setattr(publish.requests, "post", lambda *a, **k: SimpleNamespace(
        json=lambda: {"access_token": "new", "refresh_token": "r2", "expires_in": 86400, "scope": scope}))
    try:
        publish.tiktok_auth({"work_dir": tmp_path}, stats=stats)
    finally:
        asked = parse_qs(urlparse(opened[0]).query)["scope"][0]
    return asked.split(",")


def test_tiktok_login_asks_for_stats_only_when_told_to(tmp_path, monkeypatch):
    posting = ["user.info.basic", "video.upload", "video.publish"]
    assert tiktok_login(tmp_path, monkeypatch, ",".join(posting), stats=False) == posting
    assert tiktok_login(tmp_path, monkeypatch, ",".join([*posting, "video.list"]), stats=True) == [*posting, "video.list"]
    assert config.read_json(tmp_path / "tiktok_token.json")["access_token"] == "new"


def test_stats_login_that_cannot_post_keeps_the_saved_one(tmp_path, monkeypatch):
    saved = tmp_path / "tiktok_token.json"
    saved.write_text('{"access_token": "old"}')
    with pytest.raises(SystemExit, match="missing video.publish"):
        tiktok_login(tmp_path, monkeypatch, "user.info.basic,video.upload,video.list", stats=True)
    assert config.read_json(saved) == {"access_token": "old"}


def test_tiktok_refresh_waits_for_another_process_and_reuses_its_token(tmp_path, monkeypatch):
    for key in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"):
        monkeypatch.setenv(key, "x")
    cfg = {"work_dir": tmp_path}
    config.write_json(tmp_path / "tiktok_token.json", {"access_token": "old", "refresh_token": "r1", "expires_at": 0})
    refreshed = []

    def post(url, data, timeout):
        refreshed.append(data["refresh_token"])
        time.sleep(0.2)
        return SimpleNamespace(json=lambda: {"access_token": "new", "refresh_token": "r2", "expires_in": 86400})

    monkeypatch.setattr(publish.requests, "post", post)
    with ThreadPoolExecutor() as pool:
        assert list(pool.map(lambda _: publish.tiktok_token(cfg), range(2))) == ["new", "new"]
    assert refreshed == ["r1"]


def test_login_tokens_live_in_secrets_not_work():
    from storypipe.config import ROOT
    cfg = config.load()
    assert REAL_TOKEN_DIR(cfg) == ROOT / "secrets"
    assert cfg["secrets_dir"] != cfg["work_dir"]


def test_youtube_upload_records_the_account_it_used(tmp_path, monkeypatch):
    cfg = {**review(tmp_path, "vid", "A clean crash\n\n#gta6\n"), "memes_dir": tmp_path / "memes"}
    cfg["memes_dir"].mkdir()
    (cfg["memes_dir"] / "vid.md").write_text("")
    used = []
    insert = SimpleNamespace(insert=lambda **k: SimpleNamespace(next_chunk=lambda: (None, {"id": "yt1"})))
    monkeypatch.setattr(publish, "youtube_client", lambda c, account: used.append(account) or SimpleNamespace(
        videos=lambda: insert))
    assert publish.upload_youtube(cfg, "vid")["account"] == "gta" and used == ["gta"]


@pytest.mark.parametrize("size, pieces", [
    (3_000_000, 1),      # under 5 MB: TikTok wants it whole
    (64_000_000, 1),
    (64_000_001, 2),     # over 64 MB: TikTok refuses a single piece
    (150_000_000, 4),
])
def test_tiktok_upload_follows_the_chunk_rules(tmp_path, monkeypatch, size, pieces):
    cfg = review(tmp_path, "vid", "Title\n\n#gta6\n")
    cfg["publish"] = {"tiktok": {"mode": "inbox"}}
    video = cfg["review_dir"] / "vid.mp4"
    with video.open("wb") as f:
        f.write(b"start")
        f.truncate(size)
    sent, declared = [], {}

    def post(url, json, **_):
        if url.endswith("/init/"):
            declared.update(json["source_info"])
            return SimpleNamespace(json=lambda: {"data": {"upload_url": "https://upload", "publish_id": "p"}})
        return SimpleNamespace(json=lambda: {"data": {"status": "SEND_TO_USER_INBOX"}})

    def put(url, data, headers, **_):
        first, last = map(int, headers["Content-Range"].split()[1].split("/")[0].split("-"))
        assert headers["Content-Range"].endswith(f"/{size}")
        assert len(data) == int(headers["Content-Length"]) == last - first + 1
        sent.append((first, last))
        return SimpleNamespace(status_code=201 if last == size - 1 else 206, text="")

    monkeypatch.setattr(publish, "tiktok_token", lambda cfg: "t")
    monkeypatch.setattr(publish.requests, "post", post)
    monkeypatch.setattr(publish.requests, "put", put)
    assert publish.upload_tiktok(cfg, "vid")["status"] == "SEND_TO_USER_INBOX"

    assert len(sent) == pieces == declared["total_chunk_count"] == size // declared["chunk_size"]
    assert declared["video_size"] == size and declared["chunk_size"] <= 64_000_000
    assert sent[0][0] == 0 and sent[-1][1] == size - 1
    assert all(b[0] == a[1] + 1 for a, b in zip(sent, sent[1:]))
