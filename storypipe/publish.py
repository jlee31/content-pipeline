"""`upload <id ...> [--yt] [--tt] [--ig] [--at ISO8601]`: post output/review/<id>.mp4 to YouTube, TikTok
and/or Instagram with the caption from output/review/<id>.txt, then mark it posted. No platform flag posts
to YouTube and TikTok (both land private); Instagram is public-only, so it's never part of the default and
must be asked for with --ig. Each result is recorded in work/published.json.

YouTube: a Google OAuth desktop client at secrets/youtube_client_secret.json; the first run opens a browser,
one token per account (stories, gta, lc) in secrets/youtube_token_<account>.json. Videos from an unverified API app are forced private by Google.
TikTok: TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET / TIKTOK_REDIRECT_URI in .env; run `tiktok-auth` once (it
needs a terminal; `--stats` also asks for video stats). `mode: direct` posts to the account at `tiktok.privacy` (unaudited apps only allow
SELF_ONLY; the post lands private and you flip it public in-app). `mode: inbox` only sends an expiring
app notification.
Instagram: a Meta app with an Instagram-login configuration (no Facebook Page needed) and a
professional/Creator account added as an Instagram Tester. Generate the account's non-expiring access token
in the app's "Create an access token" step and put it with the account id in .env as IG_ACCESS_TOKEN /
IG_USER_ID (no auth command, no refresh). The mp4 is uploaded to Instagram directly. A public URL fetch
fails container processing with error 2207077."""
import fcntl
import os
import re
import time
import webbrowser
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from storypipe import db, publication, tunnel
from storypipe.config import ROOT, mark_posted, read_json, write_json

DEFAULTS = {
    "youtube": {"privacy": "private", "category": "22", "shorts_tag": True},
    "tiktok": {"mode": "direct", "privacy": "SELF_ONLY"},  # unaudited apps only allow SELF_ONLY; never default to public
    "instagram": {"share_to_feed": True},
}
# Full youtube scope: upload + thumbnails.set + videos.list/update (upload-only can't read back or fix metadata)
YT_SCOPES = ["https://www.googleapis.com/auth/youtube"]
YT_ANALYTICS_SCOPES = ["https://www.googleapis.com/auth/yt-analytics.readonly",
                       "https://www.googleapis.com/auth/youtube.readonly"]
TT_API = "https://open.tiktokapis.com/v2"
TT_SCOPES = "user.info.basic,video.upload,video.publish"
TT_STATS_SCOPE = "video.list"  # opt-in (tiktok-auth --stats), so a login for posting never depends on the app having it
IG_API = "https://graph.facebook.com/v22.0"  # Instagram-login config publishes via the Facebook Graph


def settings(cfg):
    user = cfg.get("publish") or {}
    return {k: {**v, **(user.get(k) or {})} for k, v in DEFAULTS.items()}


# ---- metadata --------------------------------------------------------------------------------------------

def youtube_title(cfg, item_id, title):
    tagged = settings(cfg)["youtube"]["shorts_tag"] and "#shorts" not in title.lower() and not item_id.startswith("leet-")
    limit = 91 if tagged else 100
    if len(title) > limit:
        match = re.search(r" \(Part \d+\)$", title)
        title = title[:limit - len(match[0])].rstrip() + match[0] if match else title[:limit].rstrip()
    return f"{title} #Shorts" if tagged else title


YOUTUBE_TITLE = "YouTube title: "  # this line of output/review/<id>.txt is only ever the YouTube title


def _paragraphs(text):
    return [p.strip() for p in text.split("\n\n") if p.strip()]


def caption_paragraphs(text):
    """The post caption, hashtags and credits. The YouTube title line is left out."""
    return [p for i, p in enumerate(_paragraphs(text)) if i == 0 or not p.startswith(YOUTUBE_TITLE)]


def written_youtube_title(text):
    """The clip's own YouTube title, or None when it has none."""
    for p in _paragraphs(text)[1:]:
        if p.startswith(YOUTUBE_TITLE):
            return p[len(YOUTUBE_TITLE):].replace("\n", " ").strip() or None
    return None


def metadata(cfg, item_id):
    """Title, description, tags and a TikTok caption from output/review/<id>.txt (title, hashtag line, credits)."""
    txt = (cfg["review_dir"] / f"{item_id}.txt").read_text()
    paras = caption_paragraphs(txt)
    title = paras[0].replace("\n", " ")
    tags = [w.lstrip("#") for p in paras[1:] for w in p.split() if w.startswith("#")]
    rest = [p for p in paras[1:] if not p.startswith("#")]
    yt_title = youtube_title(cfg, item_id, written_youtube_title(txt) or title)
    description = "\n\n".join([title, " ".join(f"#{t}" for t in tags), *rest]).strip()
    caption = f"{title} " + " ".join(f"#{t}" for t in tags)
    return {"title": yt_title, "post_title": youtube_title(cfg, item_id, title), "description": description[:5000], "tags": tags, "caption": caption[:2200]}


def ig_caption(meta):
    """Instagram caption: post title plus up to 30 hashtags (Instagram's per-post limit), under 2200 chars."""
    title, tags = meta["post_title"].replace(" #Shorts", ""), meta["tags"][:30]
    return (f"{title} " + " ".join(f"#{t}" for t in tags)).strip()[:2200]


# ---- YouTube ---------------------------------------------------------------------------------------------

ACCOUNTS = ("stories", "gta", "lc")


def yt_account(cfg, item_id):
    """Which YouTube account an id posts to: the one its upload recorded, else leet-* -> lc, a gameplay clip -> gta,
    anything else -> stories."""
    recorded = publication.read(cfg).get(item_id, {}).get("youtube", {}).get("account")
    if recorded in ACCOUNTS:
        return recorded
    if item_id.startswith("leet-"):
        return "lc"
    return "gta" if db.is_meme(cfg, item_id) else "stories"


def yt_secret():
    return ROOT / "secrets" / "youtube_client_secret.json"


def token_dir(cfg):
    """Where login tokens live (secrets/). Tests point this at their temp work dir."""
    return cfg["secrets_dir"]


def yt_token(cfg, account):
    return token_dir(cfg) / f"youtube_token_{account}.json"


def youtube_account_status(cfg, account):
    """Storydesk's account check: {account, status, message}, never token contents. status is connected,
    expired (no refresh token), signin (missing / unreadable / revoked login), or unknown.
    An expired access token with a refresh token is refreshed and saved."""
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials

    def out(status, message):
        return {"account": account, "status": status, "message": message}

    def connected(creds, message):
        if not creds.has_scopes(YT_ANALYTICS_SCOPES):
            return out("connected", "Signed in for uploads. Analytics access is optional and requires consent.")
        return out("connected", message)

    if account not in ACCOUNTS:
        raise ValueError(f"unknown YouTube account {account!r}")
    if not yt_secret().exists():
        return out("unknown", "OAuth client missing: put it at secrets/youtube_client_secret.json")
    token = yt_token(cfg, account)
    if not token.exists():
        return out("signin", "not signed in yet")
    try:
        creds = Credentials.from_authorized_user_file(str(token))
    except (ValueError, OSError):
        return out("signin", "saved login is unreadable; sign in again")
    if creds.valid:
        return connected(creds, "signed in")
    if not creds.refresh_token:
        return out("expired", "login expired and can't be refreshed; sign in again")
    try:
        creds.refresh(Request())
    except RefreshError:
        return out("signin", "Google revoked or expired this login; sign in again")
    except Exception as e:  # network / Google outage: the login may still be fine
        return out("unknown", f"couldn't reach Google ({type(e).__name__})")
    token.write_text(creds.to_json())
    return connected(creds, "signed in (token refreshed)")


def _youtube_credentials(cfg, account, interactive, force):
    """interactive=False (background callers): never open a browser login, raise SystemExit instead.
    force=True: ignore the saved login and always run the browser sign-in."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    secret = yt_secret()
    if not secret.exists():
        raise SystemExit("YouTube: put your Google OAuth desktop client at secrets/youtube_client_secret.json (see README)")
    token = yt_token(cfg, account)
    creds = Credentials.from_authorized_user_file(str(token)) if token.exists() and not force else None
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        elif not interactive:
            raise SystemExit(f"YouTube: no saved login for '{account}' (run `youtube-auth {account}`)")
        else:
            print(f"YouTube: log in with the Google account / channel for '{account}'", flush=True)
            creds = InstalledAppFlow.from_client_secrets_file(
                str(secret), YT_SCOPES + YT_ANALYTICS_SCOPES).run_local_server(port=0, prompt="consent")
        token.write_text(creds.to_json())
    return creds


def youtube_client(cfg, account="stories", interactive=True, force=False):
    from googleapiclient.discovery import build

    return build("youtube", "v3", credentials=_youtube_credentials(cfg, account, interactive, force))


def youtube_analytics_client(cfg, account):
    from googleapiclient.discovery import build

    creds = _youtube_credentials(cfg, account, interactive=False, force=False)
    if not creds.has_scopes(YT_ANALYTICS_SCOPES):
        raise SystemExit(f"Sign in again to allow analytics for '{account}'.")
    return build("youtubeAnalytics", "v2", credentials=creds)


def upload_youtube(cfg, item_id, publish_at=None):
    from googleapiclient.http import MediaFileUpload

    account = yt_account(cfg, item_id)
    yt = youtube_client(cfg, account)
    meta, s = metadata(cfg, item_id), settings(cfg)["youtube"]
    status = {"privacyStatus": s["privacy"], "selfDeclaredMadeForKids": False}
    if publish_at:
        status.update(privacyStatus="private", publishAt=publish_at)
    body = {"snippet": {"title": meta["title"], "description": meta["description"], "tags": meta["tags"],
                        "categoryId": "27" if item_id.startswith("leet-") else str(s["category"])},  # 27 Education
            "status": status}
    video = cfg["review_dir"] / f"{item_id}.mp4"
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(video), mimetype="video/mp4", chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    thumb = cfg["review_dir"] / f"{item_id}.jpg"
    if thumb.exists():
        try:
            yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(thumb))).execute()
        except Exception as e:  # needs a verified phone on the channel; not worth failing the upload
            print(f"  youtube: thumbnail skipped ({str(e)[:80]})")
    return {"id": vid, "url": f"https://youtu.be/{vid}", "privacy": status["privacyStatus"], "publish_at": publish_at,
            "account": account}


# ---- TikTok ----------------------------------------------------------------------------------------------

def tiktok_env():
    key, secret, redirect = (os.getenv(k) for k in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"))
    if not (key and secret and redirect):
        raise SystemExit("TikTok: add TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET and TIKTOK_REDIRECT_URI to .env (see README)")
    return key, secret, redirect


def auth_url(key, redirect, state, scopes=TT_SCOPES):
    return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(
        {"client_key": key, "scope": scopes, "response_type": "code", "redirect_uri": redirect, "state": state})


def code_from(pasted):
    """The `code` from a pasted redirect URL, or the pasted code itself."""
    pasted = pasted.strip()
    q = parse_qs(urlparse(pasted).query) if "?" in pasted else {}
    return (q.get("code") or [pasted])[0]


def save_token(cfg, data):
    data["expires_at"] = time.time() + int(data.get("expires_in", 86400)) - 60
    write_json(token_dir(cfg) / "tiktok_token.json", data)
    return data


def token_scopes(data):
    return {s.strip() for s in (data.get("scope") or "").split(",") if s.strip()}


def tiktok_auth(cfg, stats=False):
    """One-time login: open the consent page, paste the redirect URL back. Needs a terminal.

    stats=True also asks for video.list. Its login replaces the saved one only if it can still post."""
    key, secret, redirect = tiktok_env()
    state = str(int(time.time()))
    url = auth_url(key, redirect, state, f"{TT_SCOPES},{TT_STATS_SCOPE}" if stats else TT_SCOPES)
    print("Open this URL, log in to TikTok, approve, then paste the URL you were redirected to:\n\n" + url + "\n")
    webbrowser.open(url)
    code = code_from(input("redirect URL or code: "))
    resp = requests.post(f"{TT_API}/oauth/token/", data={
        "client_key": key, "client_secret": secret, "code": code,
        "grant_type": "authorization_code", "redirect_uri": redirect}, timeout=30)
    data = resp.json()
    if "access_token" not in data:
        raise SystemExit(f"TikTok auth failed: {data}")
    granted = token_scopes(data)
    if stats and (missing := set(TT_SCOPES.split(",")) - granted):
        raise SystemExit(f"TikTok: this login can't post (missing {', '.join(sorted(missing))}), so the saved one was "
                         "kept. Run it again and leave every permission on.")
    save_token(cfg, data)
    print(f"tiktok: logged in as open_id {data.get('open_id', '?')}; token saved")
    if TT_STATS_SCOPE in granted:
        print("tiktok: video stats are on")
    else:
        print("tiktok: posting only; `tiktok-auth --stats` adds video stats once the TikTok app has video.list")


def tiktok_token(cfg):
    path = token_dir(cfg) / "tiktok_token.json"
    if not path.exists():
        tiktok_env()  # missing keys come first: the login needs them
        raise SystemExit("TikTok: run `.venv/bin/python -m storypipe tiktok-auth` once in a terminal")
    # A refresh can replace the refresh token, so a scheduled stats pull and an upload mustn't both do it.
    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        return _tiktok_token(cfg, path)


def _tiktok_token(cfg, path):
    key, secret, _ = tiktok_env()
    tok = read_json(path)
    if time.time() < tok.get("expires_at", 0):
        return tok["access_token"]
    resp = requests.post(f"{TT_API}/oauth/token/", data={
        "client_key": key, "client_secret": secret, "grant_type": "refresh_token",
        "refresh_token": tok["refresh_token"]}, timeout=30)
    data = resp.json()
    if "access_token" not in data:
        raise SystemExit(f"TikTok token refresh failed ({data}); run tiktok-auth again")
    return save_token(cfg, data)["access_token"]


def tiktok_creator_info(headers):
    """Required before a direct post: the creator's allowed privacy levels and interaction toggles.
    Unaudited apps only get SELF_ONLY back, so we check against this instead of letting TikTok reject."""
    r = requests.post(f"{TT_API}/post/publish/creator_info/query/", headers=headers, timeout=30).json()
    if r.get("error", {}).get("code", "ok") != "ok":
        raise SystemExit(f"TikTok creator info failed: {r['error']}")
    return r["data"]


def _tiktok_direct_post_info(cfg, item_id, info):
    """Build post_info for a direct post, honoring the creator's privacy options and interaction locks."""
    privacy = settings(cfg)["tiktok"]["privacy"]
    allowed = info.get("privacy_level_options", [])
    if privacy not in allowed:
        raise SystemExit(
            f"TikTok: '{privacy}' not allowed for this account (allowed: {', '.join(allowed) or 'none'}). "
            f"Unaudited apps only allow SELF_ONLY; set publish.tiktok.privacy accordingly in config.yaml.")
    return {"title": metadata(cfg, item_id)["caption"], "privacy_level": privacy,
            "disable_comment": info.get("comment_disabled", False),
            "disable_duet": info.get("duet_disabled", False),
            "disable_stitch": info.get("stitch_disabled", False),
            "video_cover_timestamp_ms": 1000}


def tiktok_chunks(size):
    """(chunk_size, count) for a video. TikTok takes up to 64 MB in one piece; a bigger file goes in
    32 MB pieces, with the leftover bytes added to the last one."""
    chunk = size if size <= 64_000_000 else 32_000_000
    return chunk, size // chunk


def upload_tiktok(cfg, item_id):
    s = settings(cfg)["tiktok"]
    token = tiktok_token(cfg)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    video = cfg["review_dir"] / f"{item_id}.mp4"
    size = video.stat().st_size
    chunk, count = tiktok_chunks(size)
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": chunk, "total_chunk_count": count}
    if s["mode"] == "direct":
        body = {"post_info": _tiktok_direct_post_info(cfg, item_id, tiktok_creator_info(headers)),
                "source_info": source}
        init = requests.post(f"{TT_API}/post/publish/video/init/", json=body, headers=headers, timeout=30).json()
    else:
        init = requests.post(f"{TT_API}/post/publish/inbox/video/init/", json={"source_info": source},
                             headers=headers, timeout=30).json()
    if init.get("error", {}).get("code", "ok") != "ok":
        raise SystemExit(f"TikTok init failed: {init['error']}")
    data = init["data"]
    with video.open("rb") as f:
        for i in range(count):
            first = i * chunk
            final = i == count - 1
            piece = f.read() if final else f.read(chunk)
            put = requests.put(data["upload_url"], data=piece, timeout=600, headers={
                "Content-Type": "video/mp4", "Content-Length": str(len(piece)),
                "Content-Range": f"bytes {first}-{first + len(piece) - 1}/{size}"})
            if put.status_code not in ((200, 201) if final else (206,)):
                raise SystemExit(f"TikTok upload failed: HTTP {put.status_code} {put.text[:200]}")
    status = "UNKNOWN"
    video_ids = []
    for _ in range(12):
        r = requests.post(f"{TT_API}/post/publish/status/fetch/", json={"publish_id": data["publish_id"]},
                          headers=headers, timeout=30).json()
        payload = r.get("data", {})
        status = payload.get("status", status)
        video_ids = payload.get("publicaly_available_post_id") or payload.get("publicly_available_post_id") or video_ids
        if status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX", "FAILED"):
            break
        time.sleep(5)
    if status == "FAILED":
        raise SystemExit(f"TikTok publish failed: {r.get('data', {}).get('fail_reason')}")
    result = {"publish_id": data["publish_id"], "status": status, "mode": s["mode"],
              "privacy": s["privacy"] if s["mode"] == "direct" else None}
    if video_ids:
        result["id"] = str(video_ids[0])
        result["url"] = f"https://www.tiktok.com/@/video/{video_ids[0]}"
    return result


# ---- Instagram -------------------------------------------------------------------------------------------

def instagram_creds():
    """The Instagram account id and its non-expiring access token, from IG_USER_ID / IG_ACCESS_TOKEN in
    .env. Both are generated once in the Meta app's 'Create an access token' step (System User Token)."""
    user_id, token = os.getenv("IG_USER_ID"), os.getenv("IG_ACCESS_TOKEN")
    if not (user_id and token):
        raise SystemExit("Instagram: add IG_USER_ID and IG_ACCESS_TOKEN to .env (see README)")
    return token, user_id


def instagram_account_status(cfg=None):
    """Storydesk's account check: {status, message}, never the token itself. status is connected,
    signin (missing credentials) or unknown (couldn't reach Instagram / token rejected)."""
    def out(status, message):
        return {"status": status, "message": message}

    user_id, token = os.getenv("IG_USER_ID"), os.getenv("IG_ACCESS_TOKEN")
    if not (user_id and token):
        return out("signin", "add IG_USER_ID and IG_ACCESS_TOKEN to .env")
    try:
        r = requests.get(f"{IG_API}/{user_id}", params={"fields": "username"},
                         headers=_ig_headers(token), timeout=30).json()
    except Exception as e:  # network / Instagram outage: the token may still be fine
        return out("unknown", f"couldn't reach Instagram ({type(e).__name__})")
    if "error" in r:
        return out("signin", "token rejected by Instagram; generate a new one in the Meta app")
    return out("connected", f"signed in as @{r.get('username', user_id)}")


def _ig_headers(token):
    """Send the access token in the Authorization header, never as an `access_token` query param: a
    connection error includes the request URL (with its query string) in its message, and `explain(e)`
    prints that to stdout and the Storydesk job log."""
    return {"Authorization": f"Bearer {token}"}


def _ig_post(path, token, **data):
    r = requests.post(f"{IG_API}/{path}", data=data, headers=_ig_headers(token), timeout=60).json()
    if "error" in r:
        raise SystemExit(f"Instagram: {r['error'].get('message', r['error'])}")
    return r


def _ig_upload_file(uri, token, path):
    """Send the mp4 bytes to the container. Instagram's video_url fetch dies with error 2207077."""
    host = urlparse(uri).hostname or ""
    if host != "rupload.facebook.com":
        raise SystemExit("Instagram: upload address was not rupload.facebook.com")
    size = path.stat().st_size
    with path.open("rb") as handle:
        r = requests.post(uri, data=handle, headers={
            "Authorization": f"OAuth {token}", "offset": "0", "file_size": str(size)}, timeout=180)
    try:
        body = r.json()
    except ValueError:
        raise SystemExit(f"Instagram: upload failed ({r.status_code})")
    if body.get("error"):
        raise SystemExit(f"Instagram: {body['error'].get('message', body['error'])}")
    if not body.get("success"):
        raise SystemExit(f"Instagram: upload failed ({body.get('message') or r.status_code})")


def upload_instagram(cfg, item_id, get_url=None):
    """Publish the Reel by uploading the file. `get_url` is unused; older callers passed a public tunnel."""
    token, ig_user_id = instagram_creds()
    s = settings(cfg)["instagram"]
    path = cfg["review_dir"] / f"{item_id}.mp4"
    container = _ig_post(ig_user_id + "/media", token, media_type="REELS", upload_type="resumable",
                         caption=ig_caption(metadata(cfg, item_id)),
                         share_to_feed=str(s["share_to_feed"]).lower())
    creation_id = container["id"]
    version = IG_API.rstrip("/").rsplit("/", 1)[-1]
    uri = container.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{version}/{creation_id}"
    _ig_upload_file(uri, token, path)
    _ig_wait_finished(creation_id, token)
    media = _ig_post(ig_user_id + "/media_publish", token, creation_id=creation_id)
    media_id = media["id"]
    return {"id": media_id, "url": _ig_permalink(media_id, token), "status": "PUBLISH_COMPLETE"}


class _IgBatchTunnel:
    """One Cloudflare tunnel shared across a run's Instagram uploads, opened lazily on first use and torn
    down at the end. trycloudflare rate-limits tunnel creation, so a 32-video batch must not open 32."""

    def __init__(self, directory, allow):
        self.directory, self.allow = directory, allow
        self._cm, self._base, self._failed = None, None, None

    def url(self, name):
        if self._failed is not None:
            raise self._failed  # one tunnel attempt per run: don't hammer trycloudflare on each item
        if self._cm is None:
            cm = tunnel.public_dir(self.directory, self.allow)
            try:
                self._base = cm.__enter__()
            except SystemExit as e:
                self._failed = e
                raise
            self._cm = cm
        return f"{self._base}/{name}"

    def close(self):
        if self._cm is not None:
            self._cm.__exit__(None, None, None)
            self._cm = None


def _ig_wait_finished(creation_id, token, tries=40):
    """Poll the container until Instagram finishes fetching/transcoding the video."""
    status = "IN_PROGRESS"
    for _ in range(tries):
        r = requests.get(f"{IG_API}/{creation_id}", params={"fields": "status_code,status"},
                         headers=_ig_headers(token), timeout=30).json()
        status = r.get("status_code", status)
        if status == "FINISHED":
            return
        if status in ("ERROR", "EXPIRED"):
            raise SystemExit(f"Instagram: container {status} ({r.get('status', '')})")
        time.sleep(5)
    raise SystemExit(f"Instagram: container still {status} after waiting; try again")


def _ig_permalink(media_id, token):
    try:
        r = requests.get(f"{IG_API}/{media_id}", params={"fields": "permalink"},
                         headers=_ig_headers(token), timeout=30).json()
        return r.get("permalink") or f"https://www.instagram.com/reel/{media_id}/"
    except Exception:
        return f"https://www.instagram.com/reel/{media_id}/"


# ---- command ---------------------------------------------------------------------------------------------

YT_ERRORS = {  # Google error reason -> what to tell the user
    "uploadLimitExceeded": "channel hit YouTube's daily upload limit (rolling 24h); try again tomorrow, the video stays in review",
    "quotaExceeded": "YouTube API daily quota used up (resets at midnight Pacific); try again later",
}


def explain(e):
    """A failed upload's error, in plain words when it's a known YouTube refusal. Any `access_token=...`
    that slipped into the message (e.g. a URL in a connection error) is redacted before it's printed."""
    text = re.sub(r"access_token=[^&\s'\")]+", "access_token=REDACTED", str(e))
    for reason, msg in YT_ERRORS.items():
        if reason in text:
            return msg
    return text


def run(cfg, ids, yt=True, tt=True, ig=True, publish_at=None, *, keep_review_until_both=False):
    if ids == ["all"]:
        ids = sorted(f.stem for f in cfg["review_dir"].glob("*.mp4"))
    if not ids:
        raise SystemExit("upload <id ...> | upload all   (ids are the output/review/ file names)")
    # Which platforms must succeed before the review files are cleaned up. --keep-review-until-both (the
    # per-platform Post buttons) holds the files until every platform is done, but only Instagram that is
    # actually configured counts: otherwise a YouTube+TikTok post is never marked posted when IG_* is unset.
    ig_configured = bool(os.getenv("IG_USER_ID") and os.getenv("IG_ACCESS_TOKEN"))
    required = {name for name, selected, available in
                (("youtube", yt, True), ("tiktok", tt, True), ("instagram", ig, ig_configured))
                if selected or (keep_review_until_both and available)}
    summary = []
    # The shared tunnel serves only the mp4s this run posts, never the rest of output/review/.
    ig_allow = {f"{item_id}.mp4" for item_id in ids}
    ig_tunnel = _IgBatchTunnel(cfg["review_dir"], ig_allow)  # one shared tunnel for all Instagram posts this run
    try:
        for item_id in ids:
            if not (cfg["review_dir"] / f"{item_id}.mp4").exists():
                summary.append(f"  MISSING  {item_id}: no output/review/{item_id}.mp4")
                continue
            with publication.locked(cfg) as log:
                entry = log.get(item_id, {})
                complete = {u["platform"] for u in db.uploads(cfg, item_id) if u["remote_id"]} | entry.keys()
                ok = True
                for name, on, fn in (("youtube", yt, lambda: upload_youtube(cfg, item_id, publish_at)),
                                     ("tiktok", tt, lambda: upload_tiktok(cfg, item_id)),
                                     ("instagram", ig, lambda: upload_instagram(cfg, item_id, ig_tunnel.url))):
                    if on and name in complete:
                        prior = entry.get(name) or next((u for u in db.uploads(cfg, item_id) if u["platform"] == name), {})
                        where = prior.get("url") or prior.get("remote_id") or prior.get("id") or "recorded"
                        summary.append(f"  skip     {item_id} -> {name}: already uploaded ({where})")
                    if not on or name in complete:
                        continue
                    print(f"{item_id}: uploading to {name}...", flush=True)
                    try:
                        result = publication.record(cfg, log, item_id, name, {**fn(), "method": "api"})
                        complete.add(name)
                        summary.append(f"  ok       {item_id} -> {name} {result.get('url') or result.get('status')}")
                    except (Exception, SystemExit) as e:
                        ok = False
                        summary.append(f"  FAIL     {item_id} -> {name}: {explain(e)}")
                from storypipe import handpost
                intended = set(handpost.intended_platforms(cfg))
                if ok and required.issubset(complete) and intended.issubset(complete):
                    mark_posted(cfg, [item_id])
                    summary.append(f"  posted   {item_id}")
                elif ok:
                    handpost.sync_tracking(cfg)
    finally:
        ig_tunnel.close()
    print("\nupload done:\n" + "\n".join(summary))
    return summary
