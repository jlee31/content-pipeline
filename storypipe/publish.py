"""`upload <id ...> [--yt] [--tt] [--at ISO8601]`: post output/review/<id>.mp4 to YouTube and/or TikTok with the caption
from output/review/<id>.txt, then mark it posted. Each result is recorded in work/published.json.

YouTube: a Google OAuth desktop client at secrets/youtube_client_secret.json; the first run opens a browser,
one token per account (stories, gta, lc) in work/youtube_token_<account>.json. Videos from an unverified API app are forced private by Google.
TikTok: TIKTOK_CLIENT_KEY / TIKTOK_CLIENT_SECRET / TIKTOK_REDIRECT_URI in .env; run `tiktok-auth` once (it
needs a terminal). Unaudited apps can only upload to your drafts (`mode: inbox`) or post SELF_ONLY."""
import os
import re
import time
import webbrowser
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from storypipe import db, publication
from storypipe.config import ROOT, mark_posted, read_json, write_json

DEFAULTS = {
    "youtube": {"privacy": "private", "category": "22", "shorts_tag": True},
    "tiktok": {"mode": "inbox", "privacy": "SELF_ONLY"},
}
# Full youtube scope: upload + thumbnails.set + videos.list/update (upload-only can't read back or fix metadata)
YT_SCOPES = ["https://www.googleapis.com/auth/youtube"]
YT_ANALYTICS_SCOPES = ["https://www.googleapis.com/auth/yt-analytics.readonly",
                       "https://www.googleapis.com/auth/youtube.readonly"]
TT_API = "https://open.tiktokapis.com/v2"
TT_SCOPES = "user.info.basic,video.upload,video.publish"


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


def caption_paragraphs(text):
    return [p.strip() for p in text.split("\n\n") if p.strip()]


def metadata(cfg, item_id):
    """Title, description, tags and a TikTok caption from output/review/<id>.txt (title, hashtag line, credits)."""
    txt = (cfg["review_dir"] / f"{item_id}.txt").read_text()
    paras = caption_paragraphs(txt)
    title = paras[0].replace("\n", " ")
    tags = [w.lstrip("#") for p in paras[1:] for w in p.split() if w.startswith("#")]
    rest = [p for p in paras[1:] if not p.startswith("#")]
    yt_title = youtube_title(cfg, item_id, title)
    description = "\n\n".join([title, " ".join(f"#{t}" for t in tags), *rest]).strip()
    caption = f"{title} " + " ".join(f"#{t}" for t in tags)
    return {"title": yt_title, "description": description[:5000], "tags": tags, "caption": caption[:2200]}


# ---- YouTube ---------------------------------------------------------------------------------------------

ACCOUNTS = ("stories", "gta", "lc")


def yt_account(cfg, item_id):
    """Which YouTube account an id posts to: leet-* -> lc, a content/gta/memes/<id>.md clip -> gta, else stories."""
    if item_id.startswith("leet-"):
        return "lc"
    return "gta" if (cfg["memes_dir"] / f"{item_id}.md").exists() else "stories"


def yt_secret():
    return ROOT / "secrets" / "youtube_client_secret.json"


def yt_token(cfg, account):
    return cfg["work_dir"] / f"youtube_token_{account}.json"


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

    yt = youtube_client(cfg, yt_account(cfg, item_id))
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
    return {"id": vid, "url": f"https://youtu.be/{vid}", "privacy": status["privacyStatus"], "publish_at": publish_at}


# ---- TikTok ----------------------------------------------------------------------------------------------

def tiktok_env():
    key, secret, redirect = (os.getenv(k) for k in ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "TIKTOK_REDIRECT_URI"))
    if not (key and secret and redirect):
        raise SystemExit("TikTok: add TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET and TIKTOK_REDIRECT_URI to .env (see README)")
    return key, secret, redirect


def auth_url(key, redirect, state):
    return "https://www.tiktok.com/v2/auth/authorize/?" + urlencode(
        {"client_key": key, "scope": TT_SCOPES, "response_type": "code", "redirect_uri": redirect, "state": state})


def code_from(pasted):
    """The `code` from a pasted redirect URL, or the pasted code itself."""
    pasted = pasted.strip()
    q = parse_qs(urlparse(pasted).query) if "?" in pasted else {}
    return (q.get("code") or [pasted])[0]


def save_token(cfg, data):
    data["expires_at"] = time.time() + int(data.get("expires_in", 86400)) - 60
    write_json(cfg["work_dir"] / "tiktok_token.json", data)
    return data


def tiktok_auth(cfg):
    """One-time login: open the consent page, paste the redirect URL back. Needs a terminal."""
    key, secret, redirect = tiktok_env()
    state = str(int(time.time()))
    url = auth_url(key, redirect, state)
    print("Open this URL, log in to TikTok, approve, then paste the URL you were redirected to:\n\n" + url + "\n")
    webbrowser.open(url)
    code = code_from(input("redirect URL or code: "))
    resp = requests.post(f"{TT_API}/oauth/token/", data={
        "client_key": key, "client_secret": secret, "code": code,
        "grant_type": "authorization_code", "redirect_uri": redirect}, timeout=30)
    data = resp.json()
    if "access_token" not in data:
        raise SystemExit(f"TikTok auth failed: {data}")
    save_token(cfg, data)
    print(f"tiktok: logged in as open_id {data.get('open_id', '?')}; token saved")


def tiktok_token(cfg):
    key, secret, _ = tiktok_env()
    path = cfg["work_dir"] / "tiktok_token.json"
    if not path.exists():
        raise SystemExit("TikTok: run `.venv/bin/python -m storypipe tiktok-auth` once in a terminal")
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


def upload_tiktok(cfg, item_id):
    s = settings(cfg)["tiktok"]
    token = tiktok_token(cfg)
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    video = cfg["review_dir"] / f"{item_id}.mp4"
    size = video.stat().st_size
    source = {"source": "FILE_UPLOAD", "video_size": size, "chunk_size": size, "total_chunk_count": 1}
    if s["mode"] == "direct":
        meta = metadata(cfg, item_id)
        body = {"post_info": {"title": meta["caption"], "privacy_level": s["privacy"], "disable_duet": False,
                              "disable_comment": False, "disable_stitch": False, "video_cover_timestamp_ms": 1000},
                "source_info": source}
        init = requests.post(f"{TT_API}/post/publish/video/init/", json=body, headers=headers, timeout=30).json()
    else:
        init = requests.post(f"{TT_API}/post/publish/inbox/video/init/", json={"source_info": source},
                             headers=headers, timeout=30).json()
    if init.get("error", {}).get("code", "ok") != "ok":
        raise SystemExit(f"TikTok init failed: {init['error']}")
    data = init["data"]
    put = requests.put(data["upload_url"], data=video.read_bytes(), timeout=600, headers={
        "Content-Type": "video/mp4", "Content-Length": str(size), "Content-Range": f"bytes 0-{size - 1}/{size}"})
    if put.status_code not in (200, 201):
        raise SystemExit(f"TikTok upload failed: HTTP {put.status_code} {put.text[:200]}")
    status = "UNKNOWN"
    for _ in range(12):
        r = requests.post(f"{TT_API}/post/publish/status/fetch/", json={"publish_id": data["publish_id"]},
                          headers=headers, timeout=30).json()
        status = r.get("data", {}).get("status", status)
        if status in ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX", "FAILED"):
            break
        time.sleep(5)
    if status == "FAILED":
        raise SystemExit(f"TikTok publish failed: {r.get('data', {}).get('fail_reason')}")
    return {"publish_id": data["publish_id"], "status": status, "mode": s["mode"]}


# ---- command ---------------------------------------------------------------------------------------------

YT_ERRORS = {  # Google error reason -> what to tell the user
    "uploadLimitExceeded": "channel hit YouTube's daily upload limit (rolling 24h); try again tomorrow, the video stays in review",
    "quotaExceeded": "YouTube API daily quota used up (resets at midnight Pacific); try again later",
}


def explain(e):
    """A failed upload's error, in plain words when it's a known YouTube refusal."""
    text = str(e)
    for reason, msg in YT_ERRORS.items():
        if reason in text:
            return msg
    return text


def run(cfg, ids, yt=True, tt=True, publish_at=None, *, keep_review_until_both=False):
    if ids == ["all"]:
        ids = sorted(f.stem for f in cfg["review_dir"].glob("*.mp4"))
    if not ids:
        raise SystemExit("upload <id ...> | upload all   (ids are the output/review/ file names)")
    required = {name for name, selected in (("youtube", yt), ("tiktok", tt))
                if selected or keep_review_until_both}
    summary = []
    for item_id in ids:
        if not (cfg["review_dir"] / f"{item_id}.mp4").exists():
            summary.append(f"  MISSING  {item_id}: no output/review/{item_id}.mp4")
            continue
        with publication.locked(cfg) as log:
            entry = log.get(item_id, {})
            complete = {u["platform"] for u in db.uploads(cfg, item_id) if u["remote_id"]} | entry.keys()
            ok = True
            for name, on, fn in (("youtube", yt, lambda: upload_youtube(cfg, item_id, publish_at)),
                                 ("tiktok", tt, lambda: upload_tiktok(cfg, item_id))):
                if not on or name in complete:
                    continue
                print(f"{item_id}: uploading to {name}...", flush=True)
                try:
                    result = publication.record(cfg, log, item_id, name, fn())
                    complete.add(name)
                    summary.append(f"  ok       {item_id} -> {name} {result.get('url') or result.get('status')}")
                except (Exception, SystemExit) as e:
                    ok = False
                    summary.append(f"  FAIL     {item_id} -> {name}: {explain(e)}")
            if ok and required.issubset(complete):
                mark_posted(cfg, [item_id])
                summary.append(f"  posted   {item_id}")
    print("\nupload done:\n" + "\n".join(summary))
    return summary
