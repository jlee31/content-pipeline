"""Platform snapshots, fixed-age stats, and hand-posted links for the Storydesk Stats tab."""
import csv
import fcntl
import io
import re
from collections import defaultdict
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from statistics import mean

import requests

from storypipe import db, handpost, ingest, meme, projects, publication, publish, snapshots, voice
from storypipe.clean import human
from storypipe.config import archived_caption, posted, read_json, write_json

METRICS = ("views", "avg_view_seconds", "avg_view_pct", "engaged_views", "kept_3s")
PLAYBACK_METRICS = "engagedViews,averageViewDuration,averageViewPercentage"
PLATFORMS = ("youtube", "instagram", "tiktok")
AGE_BUCKETS = (("24h", 24), ("72h", 72), ("7d", 168))
OVERDUE_HOURS = 24  # past a mark by this much, a pull no longer says what the video had at that age
REFRESH_HOURS = 20  # same as statsRefreshInterval in desk/stats.go
STAT_FIELDS = (
    "views", "avg_view_seconds", "avg_view_pct", "likes", "comments", "privacy", "duration_s",
    "pulled_at", "published_at", "youtube_title", "engaged_views", "content_type", "kept_3s",
    "analytics_status", "reach", "shares", "saves", "age_hours", "public_at", "source", "day", "account",
)
IG_INSIGHT_METRICS = "views,reach,likes,comments,shares,saved,ig_reels_avg_watch_time,total_interactions"


def number(value):
    if value is None or value == "":
        return None
    return int(float(value))


def real(value):
    if value is None or value == "":
        return None
    return float(value)


def duration(value):
    match = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", value or "")
    if match and any(match.groups()):
        return sum(float(part or 0) * scale for part, scale in zip(match.groups(), (86400, 3600, 60, 1)))
    return None


def parse_time(value):
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def hours_between(start, end):
    start, end = parse_time(start), parse_time(end)
    if not start or not end:
        return None
    return max(0.0, (end - start).total_seconds() / 3600)


def api_error(error):
    if isinstance(error, SystemExit):
        return str(error)
    status = getattr(getattr(error, "resp", None), "status", None)
    if not status:
        return f"{type(error).__name__}: {error}" if str(error) else type(error).__name__
    details = getattr(error, "error_details", [])
    reason = next((d.get("reason") for d in details if isinstance(d, dict) and d.get("reason")), None)
    return f"HTTP {status}" + (f" ({reason})" if reason else "")


def upload_accounts(cfg):
    uploads = {u["item_id"]: u for u in db.uploads(cfg) if u["platform"] == "youtube" and u["remote_id"]}
    for item_id, entries in publication.read(cfg).items():
        youtube = entries.get("youtube", {})
        if youtube.get("id"):
            uploads[item_id] = dict(item_id=item_id, remote_id=youtube["id"], at=youtube.get("at"),
                                    privacy=youtube.get("privacy"), publish_at=youtube.get("publish_at"),
                                    public_at=youtube.get("public_at"), url=youtube.get("url"))
    grouped = defaultdict(dict)
    for item_id, upload in uploads.items():
        grouped[publish.yt_account(cfg, item_id)][item_id] = upload
    return grouped


def platform_posts(cfg):
    """Every known post on YouTube, Instagram and TikTok, including hand-linked receipts."""
    posts = {}
    for upload in db.uploads(cfg):
        if upload["platform"] in PLATFORMS:
            posts[(upload["item_id"], upload["platform"])] = dict(upload)
    for item_id, entries in publication.read(cfg).items():
        for platform, result in entries.items():
            if platform not in PLATFORMS:
                continue
            remote = result.get("id") or result.get("publish_id")
            current = posts.get((item_id, platform), {})
            posts[(item_id, platform)] = {
                "item_id": item_id, "platform": platform,
                "remote_id": remote or current.get("remote_id"),
                "url": result.get("url") or current.get("url"),
                "privacy": result.get("privacy") or current.get("privacy"),
                "publish_at": result.get("publish_at") or current.get("publish_at"),
                "public_at": result.get("public_at") or current.get("public_at"),
                "at": result.get("at") or current.get("at"),
                "publish_id": result.get("publish_id") or current.get("publish_id"),
            }
    return posts


def snapshot_public_times(cfg):
    times = {}
    with db.reader(cfg) as con:
        if con is None:
            return times
        if db.has_table(con, "publish_public_times"):
            for row in con.execute("SELECT item_id, platform, public_at FROM publish_public_times ORDER BY seq"):
                times[(row["item_id"], row["platform"])] = row["public_at"]  # the latest post wins
    return times


def public_time(cfg, post, privacy=None, published_at=None, snapshot_times=None):
    """Actual public time when known. Upload time is not used for private YouTube/TikTok posts.

    The upload record comes first: a hand-post time can be corrected there, but not on the snapshot."""
    item_id, platform = post["item_id"], post["platform"]
    snapshot_times = snapshot_public_times(cfg) if snapshot_times is None else snapshot_times
    if post.get("public_at"):
        return post["public_at"]
    if stamp := snapshot_times.get((item_id, platform)):
        return stamp
    privacy = privacy or post.get("privacy")
    if platform == "youtube":
        if privacy == "public":
            return published_at or post.get("published_at") or post.get("publish_at") or post.get("at")
        return None
    if platform == "instagram":
        return post.get("at")
    if platform == "tiktok":
        if privacy in ("public", "PUBLIC_TO_EVERYONE"):
            return published_at or post.get("at")
        return None
    return None


def due_buckets(age_hours, existing):
    if age_hours is None:
        return []
    return [name for name, hours in AGE_BUCKETS if age_hours >= hours and name not in existing]


def existing_snapshots(con, item_id, platform):
    if not db.has_table(con, "stats"):
        return set()
    columns = {row["name"] for row in con.execute("PRAGMA table_info(stats)")}
    if "snapshot" not in columns:
        return set()
    return {row["snapshot"] for row in con.execute(
        "SELECT snapshot FROM stats WHERE item_id=? AND platform=?", (item_id, platform))}


def write_stat(con, row, overwrite=True):
    payload = {key: row.get(key) for key in ("item_id", "platform", "snapshot", *STAT_FIELDS)}
    keys = ", ".join(payload)
    values = ", ".join("?" for _ in payload)
    if overwrite:
        updates = ", ".join(f"{key}=excluded.{key}" for key in payload if key not in ("item_id", "platform", "snapshot"))
        sql = f"INSERT INTO stats ({keys}) VALUES ({values}) ON CONFLICT (item_id, platform, snapshot) DO UPDATE SET {updates}"
    else:
        sql = f"INSERT OR IGNORE INTO stats ({keys}) VALUES ({values})"
    con.execute(sql, tuple(payload.values()))


def write_retention(con, item_id, platform, snapshot, curve, overwrite=True):
    if overwrite:
        con.execute("DELETE FROM retention WHERE item_id=? AND platform=? AND snapshot=?",
                    (item_id, platform, snapshot))
    elif con.execute("SELECT 1 FROM retention WHERE item_id=? AND platform=? AND snapshot=?",
                     (item_id, platform, snapshot)).fetchone():
        return
    con.executemany("INSERT OR IGNORE INTO retention VALUES (?, ?, ?, ?, ?)",
                    [(item_id, platform, snapshot, ratio, watch) for ratio, watch in curve])


def store_snapshot(con, item_id, platform, metrics, stamp, public_at, curve=None, source="api", skip_overdue=False):
    """Write the latest pull and the first observation of each reached age bucket.

    skip_overdue leaves long-past buckets empty instead of filing today's totals under them."""
    age = hours_between(public_at, stamp)
    row = {**metrics, "item_id": item_id, "platform": platform, "pulled_at": stamp,
           "public_at": public_at, "age_hours": age, "source": source, "day": stamp[:10]}
    existing = existing_snapshots(con, item_id, platform)
    buckets = [name for name in due_buckets(age, existing)
               if not (skip_overdue and age >= dict(AGE_BUCKETS)[name] + OVERDUE_HOURS)]
    with con:
        write_stat(con, {**row, "snapshot": "latest"}, overwrite=True)
        if curve is not None:
            write_retention(con, item_id, platform, "latest", curve, overwrite=True)
        for bucket in buckets:
            write_stat(con, {**row, "snapshot": bucket}, overwrite=False)
            if curve is not None:
                write_retention(con, item_id, platform, bucket, curve, overwrite=False)
    return buckets


def report_rows(analytics, remote_ids, day, dimension, metrics, **kwargs):
    result = analytics.reports().query(
        ids="channel==MINE", startDate="2013-01-01", endDate=day, filters=f"video=={remote_ids}",
        dimensions=dimension, metrics=metrics, **kwargs).execute()
    names = [header["name"] for header in result.get("columnHeaders", [])]
    return [dict(zip(names, row, strict=True)) for row in result.get("rows", [])]


def at_three_seconds(curve, seconds):
    if not curve or not seconds or seconds < 3:
        return None
    target = 3 / seconds
    for ratio, watch in curve:
        if ratio == target:
            return watch
    for (lo, a), (hi, b) in zip(curve, curve[1:]):
        if lo < target < hi:
            return a + (b - a) * (target - lo) / (hi - lo)
    return None


def playback_reports(analytics, remote, day):
    public = sorted(remote_id for remote_id, video in remote.items()
                    if video.get("status", {}).get("privacyStatus") == "public")
    playback = defaultdict(list)
    errors = {}
    # The channel report allows 200 rows, with up to five content types per video.
    for start in range(0, len(public), 40):
        batch = public[start:start + 40]
        try:
            rows = report_rows(analytics, ",".join(batch), day, "video,creatorContentType", PLAYBACK_METRICS,
                               sort="-engagedViews", maxResults=200)  # sorting by a metric not asked for is a 400
            for row in rows:
                playback[row["video"]].append(row)
        except Exception as exc:
            reason = api_error(exc)
            errors.update(dict.fromkeys(batch, reason))
            print(f"  playback report unavailable ({reason})", flush=True)
    return playback, errors


def youtube_metrics(remote, analytics, remote_id, playback, playback_error, day):
    status = remote.get("status", {})
    privacy = status.get("privacyStatus") if remote else "gone"
    counts = remote.get("statistics", {})
    snippet = remote.get("snippet", {})
    seconds = duration(remote.get("contentDetails", {}).get("duration"))
    row = {
        "views": number(counts.get("viewCount")),
        "likes": number(counts.get("likeCount")), "comments": number(counts.get("commentCount")),
        "privacy": privacy, "duration_s": seconds,
        "published_at": snippet.get("publishedAt"), "youtube_title": snippet.get("title"),
        "analytics_status": "unavailable" if privacy == "public" else None,
        "avg_view_seconds": None, "avg_view_pct": None, "engaged_views": None, "content_type": None, "kept_3s": None,
        "reach": None, "shares": None, "saves": None,
    }
    curve = []
    if analytics and privacy == "public":
        if len(playback) == 1:
            entry = playback[0]
            row.update(engaged_views=entry.get("engagedViews"), avg_view_seconds=entry.get("averageViewDuration"),
                       avg_view_pct=entry.get("averageViewPercentage"), content_type=entry.get("creatorContentType"))
            row["analytics_status"] = "available"
        else:
            row["analytics_status"] = playback_error or ("mixed content" if playback else "pending")
        try:
            points = report_rows(analytics, remote_id, day, "elapsedVideoTimeRatio", "audienceWatchRatio")
            curve = sorted((p["elapsedVideoTimeRatio"], p["audienceWatchRatio"]) for p in points)
            row["kept_3s"] = at_three_seconds(curve, seconds)
        except Exception as exc:
            reason = api_error(exc)
            row["analytics_status"] = reason
            print(f"  {remote_id}: analytics unavailable ({reason})", flush=True)
    return row, curve


def channel_uploads(yt):
    """(video id, title) of every upload on the signed-in channel, private ones included."""
    response = yt.channels().list(part="contentDetails", mine=True).execute()
    channels = response.get("items", [])
    if len(channels) != 1:
        raise ValueError("expected one signed-in YouTube channel")
    playlist = channels[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    videos = []
    token = None
    while True:
        page = yt.playlistItems().list(part="snippet,contentDetails", playlistId=playlist,
                                       maxResults=50, pageToken=token).execute()
        for row in page.get("items", []):
            if remote := row.get("contentDetails", {}).get("videoId"):
                videos.append((remote, row.get("snippet", {}).get("title")))
        token = page.get("nextPageToken")
        if not token:
            return videos


def adopt_channel_video(con, item_id, remote_id):
    """A channel video was linked to an item: move the stats kept under its video id to the item."""
    if item_id == remote_id or not con.execute(
            "SELECT 1 FROM stats WHERE item_id=? AND platform='youtube' AND account IS NOT NULL", (remote_id,)).fetchone():
        return
    with con:
        for table in ("stats", "retention"):
            con.execute(f"UPDATE OR IGNORE {table} SET item_id=? WHERE item_id=? AND platform='youtube'", (item_id, remote_id))
            con.execute(f"DELETE FROM {table} WHERE item_id=? AND platform='youtube'", (remote_id,))
        con.execute("UPDATE stats SET account=NULL WHERE item_id=? AND platform='youtube'", (item_id,))


def pull_youtube(cfg, stamp, snapshot_times):
    """Stats for every recorded upload, plus every other video on each signed-in channel."""
    total = 0
    failed = False
    recorded = upload_accounts(cfg)
    linked = {u["remote_id"] for uploads in recorded.values() for u in uploads.values()}
    with closing(db.connect(cfg)) as con:
        for account in publish.ACCOUNTS:
            uploads = dict(recorded.get(account, {}))
            if not uploads and not publish.yt_token(cfg, account).exists():
                continue
            try:
                yt = publish.youtube_client(cfg, account, interactive=False)
            except (Exception, SystemExit) as exc:
                failed = True
                print(f"{account}: Data API unavailable ({api_error(exc)})", flush=True)
                continue
            analytics = None
            try:
                analytics = publish.youtube_analytics_client(cfg, account)
            except (Exception, SystemExit) as exc:
                print(f"{account}: Analytics API unavailable ({api_error(exc)})", flush=True)
            for item_id, upload in uploads.items():
                adopt_channel_video(con, item_id, upload["remote_id"])
            # Seen on an earlier pull: ask again even if it left the channel, so it shows as gone.
            others = {row["item_id"] for row in con.execute(
                "SELECT DISTINCT item_id FROM stats WHERE platform='youtube' AND account=?", (account,))}
            try:
                others.update(remote_id for remote_id, _title in channel_uploads(yt))
            except Exception as exc:
                failed = True
                print(f"{account}: could not list channel uploads ({api_error(exc)})", flush=True)
            others -= linked
            uploads.update((remote_id, {"remote_id": remote_id}) for remote_id in others)
            remote_ids = sorted({u["remote_id"] for u in uploads.values()})
            remote = {}
            completed = set()
            for start in range(0, len(remote_ids), 50):
                batch = remote_ids[start:start + 50]
                try:
                    response = yt.videos().list(part="statistics,status,contentDetails,snippet", id=",".join(batch)).execute()
                except Exception as exc:
                    failed = True
                    print(f"{account}: videos.list failed ({api_error(exc)})", flush=True)
                    continue
                completed.update(batch)
                remote.update((v["id"], v) for v in response.get("items", []))
            print(f"{account}: {len(remote)} videos returned, {len(completed - remote.keys())} unavailable", flush=True)
            playback, errors = playback_reports(analytics, remote, stamp[:10]) if analytics else ({}, {})
            for item_id, upload in uploads.items():
                remote_id = upload["remote_id"]
                if remote_id in completed:
                    metrics, curve = youtube_metrics(remote.get(remote_id, {}), analytics, remote_id,
                                                     playback.get(remote_id, []), errors.get(remote_id), stamp[:10])
                    post = {**upload, "item_id": item_id, "platform": "youtube"}
                    public_at = public_time(cfg, post, metrics.get("privacy"), metrics.get("published_at"), snapshot_times)
                    channel_only = remote_id in others
                    store_snapshot(con, item_id, "youtube", {**metrics, "account": account if channel_only else None},
                                   stamp, public_at, curve, "api", skip_overdue=channel_only)
                    if metrics.get("privacy") == "public" and metrics.get("published_at"):
                        try:
                            snapshots.record_public_time(cfg, item_id, "youtube", metrics["published_at"])
                        except ValueError:
                            pass  # posted before publish snapshots existed
                    total += 1
    print(f"Stored {total} YouTube snapshots.", flush=True)
    return not failed


def _ig_get(path, token, **params):
    response = requests.get(f"{publish.IG_API}/{path}", params=params, headers=publish._ig_headers(token), timeout=30)
    try:
        body = response.json()
    except ValueError:
        raise RuntimeError(f"Instagram HTTP {response.status_code}")
    if "error" in body:
        error = body["error"]
        message = error.get("message", error) if isinstance(error, dict) else error
        raise RuntimeError(f"Instagram: {message}")
    return body


def instagram_insights(media_id, token):
    body = _ig_get(f"{media_id}/insights", token, metric=IG_INSIGHT_METRICS)
    values = {}
    for entry in body.get("data", []):
        raw = (entry.get("values") or [{}])[0].get("value")
        values[entry.get("name")] = raw
    media = _ig_get(media_id, token, fields="like_count,comments_count,timestamp,permalink")
    watch_ms = values.get("ig_reels_avg_watch_time")
    return {
        "views": number(values.get("views")),
        "reach": number(values.get("reach")),
        "likes": number(values.get("likes") if values.get("likes") is not None else media.get("like_count")),
        "comments": number(values.get("comments") if values.get("comments") is not None else media.get("comments_count")),
        "shares": number(values.get("shares")),
        "saves": number(values.get("saved")),
        "avg_view_seconds": None if watch_ms is None else float(watch_ms) / 1000,
        "avg_view_pct": None, "engaged_views": None, "kept_3s": None, "duration_s": None,
        "privacy": "public", "published_at": media.get("timestamp"), "youtube_title": None,
        "content_type": "REELS", "analytics_status": "available",
    }


def instagram_media(user_id, token):
    """Every post on the account, or an error if any page can't be read."""
    body = _ig_get(f"{user_id}/media", token, fields="id,caption,permalink,timestamp", limit=50)
    while True:
        yield from body.get("data", [])
        next_url = (body.get("paging") or {}).get("next")
        if not next_url:
            return
        body = requests.get(next_url, headers=publish._ig_headers(token), timeout=30).json()
        if "error" in body:
            raise RuntimeError(f"Instagram: {body['error']}")


def store_gone(con, item_id, platform, stamp):
    """The post was deleted: keep its last numbers and say so."""
    last = con.execute("SELECT * FROM stats WHERE item_id=? AND platform=? AND snapshot='latest'",
                       (item_id, platform)).fetchone()
    with con:
        write_stat(con, {**(dict(last) if last else {}), "item_id": item_id, "platform": platform,
                         "snapshot": "latest", "pulled_at": stamp, "privacy": "gone"}, overwrite=True)


def pull_instagram(cfg, stamp, snapshot_times):
    posts = {key: post for key, post in platform_posts(cfg).items() if key[1] == "instagram"}
    if not posts:
        print("instagram: no linked posts", flush=True)
        return True
    try:
        token, user_id = publish.instagram_creds()
    except (Exception, SystemExit) as exc:
        print(f"instagram: insights unavailable ({api_error(exc)})", flush=True)
        return False
    stored = 0
    failed = False
    live = None
    with closing(db.connect(cfg)) as con:
        for (item_id, platform), post in posts.items():
            media_id = post.get("remote_id")
            if not media_id:
                print(f"instagram {item_id}: no media id; link the post or enter stats by hand", flush=True)
                failed = True
                continue
            try:
                metrics = instagram_insights(media_id, token)
            except Exception as exc:
                # Instagram answers a deleted post and a missing permission alike; only the account's list tells.
                if live is None:
                    try:
                        live = {media["id"] for media in instagram_media(user_id, token)}
                    except Exception:
                        live = set()
                if live and media_id not in live:
                    store_gone(con, item_id, platform, stamp)
                    print(f"instagram {item_id}: no longer on the account", flush=True)
                    continue
                failed = True
                print(f"instagram {item_id}: insights unavailable ({api_error(exc)})", flush=True)
                continue
            public_at = public_time(cfg, post, "public", metrics.get("published_at"), snapshot_times)
            store_snapshot(con, item_id, platform, metrics, stamp, public_at, None, "api")
            stored += 1
    print(f"Stored {stored} Instagram snapshots.", flush=True)
    return not failed


def tiktok_video_id(post, headers):
    remote = post.get("remote_id") or ""
    publish_id = post.get("publish_id") or (remote if remote.startswith("v_") else None)
    if remote and not remote.startswith("v_"):
        return remote
    if not publish_id:
        return None
    response = requests.post(f"{publish.TT_API}/post/publish/status/fetch/", json={"publish_id": publish_id},
                             headers=headers, timeout=30)
    body = response.json()
    if body.get("error", {}).get("code", "ok") != "ok":
        raise RuntimeError(f"TikTok status: {body.get('error')}")
    data = body.get("data") or {}
    ids = data.get("publicaly_available_post_id") or data.get("publicly_available_post_id") or []
    return str(ids[0]) if ids else None


def tiktok_video_stats(video_ids, headers):
    response = requests.post(
        f"{publish.TT_API}/video/query/?fields=id,create_time,like_count,comment_count,share_count,view_count",
        json={"filters": {"video_ids": video_ids}}, headers=headers, timeout=30)
    body = response.json()
    if body.get("error", {}).get("code", "ok") != "ok":
        raise RuntimeError(f"TikTok video query: {body.get('error')}")
    return {video["id"]: video for video in body.get("data", {}).get("videos", [])}


def pull_tiktok(cfg, stamp, snapshot_times):
    posts = {key: post for key, post in platform_posts(cfg).items() if key[1] == "tiktok"}
    if not posts:
        print("tiktok: no linked posts", flush=True)
        return True
    try:
        token = publish.tiktok_token(cfg)
    except (Exception, SystemExit) as exc:
        print(f"tiktok: insights unavailable ({api_error(exc)})", flush=True)
        return False
    granted = publish.token_scopes(read_json(publish.token_dir(cfg) / "tiktok_token.json"))
    if granted and publish.TT_STATS_SCOPE not in granted:
        print("tiktok: this login can't read video stats; run `tiktok-auth --stats` (see README)", flush=True)
        return False
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=UTF-8"}
    resolved = {}
    failed = False
    for (item_id, _platform), post in posts.items():
        try:
            video_id = tiktok_video_id(post, headers)
        except Exception as exc:
            failed = True
            print(f"tiktok {item_id}: could not resolve video id ({api_error(exc)})", flush=True)
            continue
        if not video_id:
            failed = True
            print(f"tiktok {item_id}: no public video id yet (publish_id is not a video id)", flush=True)
            continue
        if not video_id.isdigit():  # a short share link's code; one bad id can fail the whole batch
            failed = True
            print(f"tiktok {item_id}: '{video_id}' is not a video id; log the post again with its full link", flush=True)
            continue
        resolved[item_id] = (post, video_id)
    stored = 0
    videos = {}
    ids = [video_id for _post, video_id in resolved.values()]
    for start in range(0, len(ids), 20):
        batch = ids[start:start + 20]
        try:
            videos.update(tiktok_video_stats(batch, headers))
        except Exception as exc:
            failed = True
            print(f"tiktok: video query unavailable ({api_error(exc)})", flush=True)
    with closing(db.connect(cfg)) as con:
        for item_id, (post, video_id) in resolved.items():
            video = videos.get(video_id)
            if not video:
                failed = True
                print(f"tiktok {item_id}: video {video_id} was not returned", flush=True)
                continue
            created = video.get("create_time")
            published_at = datetime.fromtimestamp(created, timezone.utc).isoformat(timespec="seconds") if created else None
            metrics = {
                "views": number(video.get("view_count")), "likes": number(video.get("like_count")),
                "comments": number(video.get("comment_count")), "shares": number(video.get("share_count")),
                "saves": None, "reach": None, "avg_view_seconds": None, "avg_view_pct": None,
                "engaged_views": None, "kept_3s": None, "duration_s": None, "privacy": post.get("privacy") or "public",
                "published_at": published_at, "youtube_title": None, "content_type": None,
                "analytics_status": "available",
            }
            public_at = public_time(cfg, {**post, "item_id": item_id, "platform": "tiktok"},
                                    metrics["privacy"], published_at, snapshot_times)
            store_snapshot(con, item_id, "tiktok", metrics, stamp, public_at, None, "api")
            stored += 1
    print(f"Stored {stored} TikTok snapshots.", flush=True)
    return not failed


def pull_log_path(cfg):
    return cfg["work_dir"] / "stats-pull.json"


def read_pull_log(cfg):
    try:
        return read_json(pull_log_path(cfg))
    except (FileNotFoundError, ValueError):
        return {}


@contextmanager
def pull_lock(cfg):
    """One pull at a time: the scheduled one and Storydesk's can start together."""
    cfg["work_dir"].mkdir(parents=True, exist_ok=True)
    with pull_log_path(cfg).with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def platforms_to_pull(cfg, when):
    """Platforms worth a scheduled pull now: a 24h/72h/7d mark passed since the last try, the last try is
    REFRESH_HOURS old, or it failed. Failures wait 1h, 2h, 4h... so a missing permission isn't hit every hour."""
    log = read_pull_log(cfg)
    due_rows = due(cfg, when)
    wanted = []
    for platform in PLATFORMS:
        last = log.get(platform) or {}
        waited = hours_between(last.get("at"), when.isoformat())
        failures = last.get("failures", 0)
        retry = min(2 ** (failures - 1), REFRESH_HOURS) if failures else REFRESH_HOURS
        # a mark is new when it passed after the last try, i.e. more recently than `waited` hours ago
        if (waited is None or waited >= retry - 0.1  # hourly runs drift by a few seconds
                or any(row["platform"] == platform and row["age_hours"] - row["due_after_hours"] < waited
                       for row in due_rows)):
            wanted.append(platform)
    return wanted


def pull(cfg, when=None, platform=None, if_due=False):
    when = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
    stamp = when.isoformat(timespec="seconds")
    pullers = {"youtube": pull_youtube, "instagram": pull_instagram, "tiktok": pull_tiktok}
    ok = True
    with pull_lock(cfg):
        wanted = [platform] if platform else list(PLATFORMS)
        if if_due:
            ready = platforms_to_pull(cfg, when)
            wanted = [name for name in wanted if name in ready]
            if not wanted:
                return True
            print(f"{stamp} pulling {', '.join(wanted)}", flush=True)
        snapshot_times = snapshot_public_times(cfg)
        for name in wanted:
            pulled = pullers[name](cfg, stamp, snapshot_times)
            log = read_pull_log(cfg)
            failures = 0 if pulled else (log.get(name) or {}).get("failures", 0) + 1
            write_json(pull_log_path(cfg), {**log, name: {"at": stamp, "failures": failures}})
            if name == "youtube" or platform:
                ok = pulled and ok
    return ok


def features(cfg):
    """Creative features per item. Prefer immutable publish snapshots; fall back to live files."""
    rows = snapshots.snapshot_features(cfg)
    tts = cfg["tts"]
    for path in sorted(cfg["scripts_dir"].glob("*")):
        if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
            continue
        try:
            story = ingest.from_text(path)
        except (OSError, ValueError):
            continue
        if story["id"] in rows:
            continue
        words = len(((story["hook"] or story["title"]) + " " + story["body"]).split())
        rows[story["id"]] = dict(kind="story", title=story["title"], hook=story["hook"], words=words,
                                 voice=voice.resolve_voice(cfg, story["voice"]), speed=story["speed"] or tts["playback"],
                                 bg=story["bg"] or "default", tts=story["tts"] or tts["backend"],
                                 part=story["part"], long=bool(story["length"]),
                                 feature_source="live")
    for path in projects.canonical_memes(cfg):
        try:
            info = meme.parse(path)
        except (OSError, ValueError, SystemExit):
            continue
        if info["id"] in rows:
            continue
        score = info.get("score")
        band = None if score is None else ("70+" if score >= 70 else "55–69" if score >= 55 else "under 55")
        rows[info["id"]] = {"kind": "meme", "score": score, "score_band": band, "feature_source": "live",
                            **{k: info[k] for k in ("title", "caption", "layout", "speed", "audio", "cc")},
                            "title_pattern": (info["title_pattern"] or None) if info.get("youtube_title") else None}
    return rows


def groups(rows):
    dims = ("kind", "voice", "speed", "words", "duration_s", "score_band", "title_pattern")
    buckets = {d: defaultdict(list) for d in dims}
    for row in rows:
        if row.get("privacy") != "public":
            continue
        if row.get("platform") not in (None, "youtube"):
            continue
        values = {d: row.get(d) for d in dims}
        if n := values["words"]:
            values["words"] = "≤250" if n <= 250 else "251–300" if n <= 300 else "301+"
        n = values["duration_s"]
        values["duration_s"] = None if n is None or n <= 0 else "<45s" if n < 45 else "45–70s" if n <= 70 else ">70s"
        for dim, label in values.items():
            if label is not None:
                buckets[dim][str(label)].append(row)
    return {
        dim: [
            {"label": label, "n": len(members), **{
                metric: mean(values) if (values := [r[metric] for r in members if r.get(metric) is not None]) else None
                for metric in METRICS}}
            for label, members in sorted(bucket.items())]
        for dim, bucket in buckets.items()
    }


def _legacy_stats(con):
    columns = {row["name"] for row in con.execute("PRAGMA table_info(stats)")}
    return "platform" not in columns or "snapshot" not in columns


def load_stat_rows(con):
    latest, buckets, curves = {}, defaultdict(dict), defaultdict(list)
    if con is None or not db.has_table(con, "stats"):
        return latest, buckets, curves
    if _legacy_stats(con):
        latest = { (r["item_id"], "youtube"): dict(r) | {"platform": "youtube", "snapshot": "latest"}
                   for r in con.execute("""
                       SELECT s.* FROM stats s WHERE s.day=(SELECT MAX(t.day) FROM stats t WHERE t.item_id=s.item_id)""") }
        if db.has_table(con, "retention"):
            for point in con.execute("""
                SELECT r.* FROM retention r
                WHERE r.day=(SELECT MAX(t.day) FROM stats t WHERE t.item_id=r.item_id)
                ORDER BY r.item_id, r.ratio"""):
                curves[(point["item_id"], "youtube")].append([point["ratio"], point["watch"]])
        return latest, buckets, curves
    for row in con.execute("SELECT * FROM stats"):
        key = (row["item_id"], row["platform"])
        data = dict(row)
        if row["snapshot"] == "latest":
            latest[key] = data
        elif row["snapshot"] in {name for name, _hours in AGE_BUCKETS}:
            buckets[key][row["snapshot"]] = data
        elif key not in latest or (data.get("pulled_at") or "") >= (latest[key].get("pulled_at") or ""):
            latest[key] = data
    if db.has_table(con, "retention"):
        columns = {row["name"] for row in con.execute("PRAGMA table_info(retention)")}
        if "platform" in columns:
            for point in con.execute("""
                SELECT r.* FROM retention r WHERE r.snapshot='latest'
                ORDER BY r.item_id, r.platform, r.ratio"""):
                curves[(point["item_id"], point["platform"])].append([point["ratio"], point["watch"]])
        else:
            for point in con.execute("SELECT r.* FROM retention r ORDER BY r.item_id, r.ratio"):
                curves[(point["item_id"], "youtube")].append([point["ratio"], point["watch"]])
    return latest, buckets, curves


def due(cfg, when=None):
    stamp = (when or datetime.now(timezone.utc)).astimezone(timezone.utc)
    snapshot_times = snapshot_public_times(cfg)
    posts = platform_posts(cfg)
    taken = defaultdict(set)
    latest = {}
    with db.reader(cfg) as con:
        if con is not None and db.has_table(con, "stats") and not _legacy_stats(con):
            for row in con.execute("SELECT * FROM stats"):
                taken[(row["item_id"], row["platform"])].add(row["snapshot"])
                if row["snapshot"] == "latest":
                    latest[(row["item_id"], row["platform"])] = dict(row)
        elif con is not None and db.has_table(con, "stats"):
            for row in con.execute("SELECT item_id FROM stats"):
                taken[(row["item_id"], "youtube")].add("latest")
    rows = []
    linked = {post["remote_id"] for post in posts.values()}
    keys = set(posts) | {key for key, row in latest.items() if not (row.get("account") and key[0] in linked)}
    for item_id, platform in sorted(keys):
        post = posts.get((item_id, platform), {"item_id": item_id, "platform": platform})
        pulled = latest.get((item_id, platform), {})
        if pulled.get("privacy") == "gone":
            continue
        public_at = (public_time(cfg, post, pulled.get("privacy") or post.get("privacy"),
                                 pulled.get("published_at"), snapshot_times) or pulled.get("public_at"))
        age = hours_between(public_at, stamp)
        for bucket, hours in AGE_BUCKETS:
            if bucket in taken[(item_id, platform)]:
                continue
            if age is None or age < hours:
                continue
            overdue = age >= hours + OVERDUE_HOURS
            if overdue and pulled.get("account"):
                continue  # pull_youtube leaves these empty
            rows.append({
                "item_id": item_id, "platform": platform, "snapshot": bucket, "public_at": public_at,
                "age_hours": age, "due_after_hours": hours, "overdue": overdue,
                "remote_id": post.get("remote_id"),
            })
    return rows


def report(cfg, when=None):
    now = when or datetime.now(timezone.utc)
    today = now.astimezone(timezone.utc).date()
    source = features(cfg)
    result = []
    snapshot_times = snapshot_public_times(cfg)
    with db.reader(cfg) as con:
        if con is not None:
            con.execute("BEGIN")
        latest, buckets, curves = load_stat_rows(con)
    posts = platform_posts(cfg)
    linked = {post["remote_id"] for post in posts.values()}
    keys = {key for key in set(posts) | set(latest) | set(buckets)
            if not (latest.get(key, {}).get("account") and key[0] in linked)}  # moves to the item on the next pull
    for item_id, platform in keys:
        post = posts.get((item_id, platform), {"item_id": item_id, "platform": platform})
        pulled = latest.get((item_id, platform), {})
        row = {"item_id": item_id, "platform": platform, **pulled}
        kind_default = "leet" if platform == "youtube" and publish.yt_account(cfg, item_id) == "lc" else "unknown"
        if channel := pulled.get("account"):
            kind_default = {"gta": "meme", "lc": "leet"}.get(channel, "story")
        row.update(source.get(item_id, {"kind": kind_default}))
        public_at = public_time(cfg, post, row.get("privacy") or post.get("privacy"),
                                row.get("published_at"), snapshot_times)
        age = hours_between(public_at, now)
        try:
            age_days = None if not public_at else max(0, (today - parse_time(public_at).date()).days)
        except (TypeError, ValueError, AttributeError):
            age_days = None
        snaps = buckets.get((item_id, platform), {})
        row.update(
            account=(channel or publish.yt_account(cfg, item_id)) if platform == "youtube" else platform,
            remote_id=post.get("remote_id"), age_days=age_days, age_hours=age, public_at=public_at,
            retention=curves[(item_id, platform)],
            snapshots={name: snaps.get(name) for name, _hours in AGE_BUCKETS},
            views_24h=(snaps.get("24h") or {}).get("views"),
            views_72h=(snaps.get("72h") or {}).get("views"),
            views_7d=(snaps.get("7d") or {}).get("views"),
        )
        result.append(row)
    result.sort(key=lambda i: (i["item_id"], i["platform"]))
    due_rows = due(cfg, now)
    return {"rows": result, "groups": groups(result), "due": due_rows,
            "last_pulled": max((r["pulled_at"] for r in result if r.get("pulled_at")), default=None)}


def record_manual(cfg, item_id, platform, metrics, when=None, public_at=None, source="manual"):
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform '{platform}'")
    stamp = (when or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    posts = platform_posts(cfg)
    post = posts.get((item_id, platform), {"item_id": item_id, "platform": platform, "at": None})
    if public_at:
        public_at = handpost.utc_time(public_at)
        post = {**post, "public_at": public_at}
        with publication.locked(cfg) as log:
            current = dict(log.get(item_id, {}).get(platform, {}))
            current["public_at"] = public_at
            if post.get("remote_id") and not current.get("id"):
                current["id"] = post["remote_id"]
            if post.get("at") and not current.get("at"):
                current["at"] = post["at"]
            current["method"] = snapshots.infer_method(cfg, item_id, platform, current)
            publication.record(cfg, log, item_id, platform, current)
    snapshot_times = snapshot_public_times(cfg)
    resolved = public_time(cfg, {**post, "item_id": item_id, "platform": platform},
                           metrics.get("privacy"), metrics.get("published_at"), snapshot_times)
    payload = {
        "views": number(metrics.get("views")), "likes": number(metrics.get("likes")),
        "comments": number(metrics.get("comments")), "shares": number(metrics.get("shares")),
        "saves": number(metrics.get("saves")), "reach": number(metrics.get("reach")),
        "avg_view_seconds": real(metrics.get("avg_view_seconds")),
        "avg_view_pct": real(metrics.get("avg_view_pct")),
        "engaged_views": number(metrics.get("engaged_views")),
        "kept_3s": real(metrics.get("kept_3s")),
        "privacy": metrics.get("privacy") or ("public" if platform == "instagram" else post.get("privacy")),
        "duration_s": real(metrics.get("duration_s")),
        "published_at": metrics.get("published_at") or resolved,
        "youtube_title": metrics.get("youtube_title"),
        "content_type": metrics.get("content_type"),
        "analytics_status": source,
    }
    with closing(db.connect(cfg)) as con:
        filled = store_snapshot(con, item_id, platform, payload, stamp, resolved, None, source)
    print(f"{item_id} {platform}: stored {source} stats"
          + (f" ({', '.join(filled)} snapshot)" if filled else ""), flush=True)
    return filled


def import_csv(cfg, path, when=None):
    text = path.read_text() if hasattr(path, "read_text") else str(path)
    if hasattr(path, "read_text"):
        handle = io.StringIO(text)
    else:
        handle = io.StringIO(text)
    reader = csv.DictReader(handle)
    if not reader.fieldnames or "item_id" not in reader.fieldnames or "platform" not in reader.fieldnames:
        raise ValueError("CSV needs item_id and platform columns")
    count = 0
    for row in reader:
        record_manual(cfg, row["item_id"].strip(), row["platform"].strip(), row, when,
                      public_at=row.get("public_at") or None, source="import")
        count += 1
    print(f"Imported {count} stats rows.", flush=True)
    return count


def normalized_title(value):
    return " ".join(re.sub(r"(?<!\S)#shorts\b", "", value or "", flags=re.I).split())


def channel_titles(yt):
    titles = defaultdict(set)
    for remote, title in channel_uploads(yt):
        if title := normalized_title(title):
            titles[title].add(remote)
    return titles


def caption_titles(cfg, item_id, fallback):
    for path in (archived_caption(cfg, item_id), cfg["review_dir"] / f"{item_id}.txt"):
        if path.is_file() and (paragraphs := publish.caption_paragraphs(path.read_text())):
            title = paragraphs[0].replace("\n", " ")
            written = publish.written_youtube_title(path.read_text())
            break
    else:
        title, written = human(fallback) if fallback else "", None
    if not title:
        return set()
    found = {title, title[:100], publish.youtube_title(cfg, item_id, title)}
    if written:  # hand posts may use either line
        found |= {written, publish.youtube_title(cfg, item_id, written)}
    return {normalized_title(t) for t in found}


def linked_ids(cfg, platform):
    return {post["remote_id"] for (item_id, plat), post in platform_posts(cfg).items()
            if plat == platform and post.get("remote_id")}


def link_manual(cfg, item_id, platform, remote_id, url=None, public_at=None, dry_run=False):
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform '{platform}'")
    if not item_id or not remote_id:
        raise ValueError("stats link needs --item and --remote")
    result = {"id": remote_id, "method": "hand"}
    if url:
        result["url"] = url
    elif platform == "youtube":
        result["url"] = f"https://youtu.be/{remote_id}"
    if public_at:
        result["public_at"] = handpost.utc_time(public_at)
    if dry_run:
        print(f"{item_id} {platform}: would link {remote_id}")
        return {item_id: remote_id}
    with publication.locked(cfg) as log:
        publication.record(cfg, log, item_id, platform, result)
    handpost.maybe_finish(cfg, item_id)  # posted only once every intended platform is recorded
    handpost.sync_tracking(cfg)
    print(f"{item_id} {platform}: linked {remote_id}")
    return {item_id: remote_id}


def link_instagram(cfg, dry_run=False):
    try:
        token, user_id = publish.instagram_creds()
    except (Exception, SystemExit) as exc:
        print(f"instagram: could not list media ({api_error(exc)}); pass --item and --remote to link by hand", flush=True)
        return {}
    titles = defaultdict(set)
    try:
        for media in instagram_media(user_id, token):
            caption = (media.get("caption") or "").split("\n", 1)[0]
            title = normalized_title(caption)
            if title:
                titles[title].add(media["id"])
    except RuntimeError as exc:
        print(f"instagram: could not list media ({exc})", flush=True)
    used = linked_ids(cfg, "instagram")
    posted_ids = posted(cfg)
    pending = posted_ids - {item_id for item_id, platform in platform_posts(cfg) if platform == "instagram"}
    source = features(cfg)
    matches = {}
    reverse = defaultdict(set)
    possible = {}
    for item_id in pending:
        wanted = caption_titles(cfg, item_id, source.get(item_id, {}).get("title"))
        remotes = set().union(*(titles.get(t, set()) for t in wanted)) - used if wanted else set()
        possible[item_id] = remotes
        for remote in remotes:
            reverse[remote].add(item_id)
    for item_id, remotes in possible.items():
        if len(remotes) == 1:
            remote = next(iter(remotes))
            if len(reverse[remote]) == 1:
                matches[item_id] = remote
    if matches and not dry_run:
        with publication.locked(cfg) as log:
            taken = linked_ids(cfg, "instagram")
            for item_id, remote in list(matches.items()):
                if remote in taken:
                    del matches[item_id]
                    continue
                publication.record(cfg, log, item_id, "instagram", {"id": remote, "method": "hand"})
                db.set_status(cfg, item_id, "posted")
                taken.add(remote)
    for item_id in sorted(pending):
        remote = matches.get(item_id)
        print(f"{item_id} instagram: {'would link' if dry_run else 'match'} {remote}" if remote
              else f"{item_id} instagram: no unique match")
    return matches


def link_youtube(cfg, dry_run=False):
    uploads = {i: u["remote_id"] for account in upload_accounts(cfg).values() for i, u in account.items()}
    used = set(uploads.values())
    posted_ids = posted(cfg)
    pending = posted_ids - uploads.keys()
    source = features(cfg)
    lookups = defaultdict(dict)
    for item_id in pending:
        titles = caption_titles(cfg, item_id, source.get(item_id, {}).get("title"))
        if titles:
            lookups[publish.yt_account(cfg, item_id)][item_id] = titles
    matches, accounts = {}, {}
    for account, candidates in lookups.items():
        try:
            available = channel_titles(publish.youtube_client(cfg, account, interactive=False))
        except (Exception, SystemExit) as exc:
            print(f"{account}: could not list channel uploads ({api_error(exc)})", flush=True)
            continue
        possible = {i: set().union(*(available.get(t, set()) for t in titles)) - used
                    for i, titles in candidates.items()}
        reverse = defaultdict(set)
        for i, remotes in possible.items():
            for remote in remotes:
                reverse[remote].add(i)
        for i, remotes in possible.items():
            if len(remotes) == 1:
                remote = next(iter(remotes))
                if len(reverse[remote]) == 1:
                    matches[i], accounts[i] = remote, account
                    used.add(remote)
    if matches and not dry_run:
        with publication.locked(cfg) as log:
            current = {i: u["remote_id"] for account in upload_accounts(cfg).values() for i, u in account.items()}
            taken = set(current.values())
            for item_id, remote in list(matches.items()):
                if item_id in current or remote in taken:
                    del matches[item_id]
                    continue
                publication.record(cfg, log, item_id, "youtube",
                                   {"id": remote, "url": f"https://youtu.be/{remote}", "method": "hand",
                                    "account": accounts[item_id]})
                db.set_status(cfg, item_id, "posted")
                taken.add(remote)
    for item_id in sorted(pending):
        remote = matches.get(item_id)
        print(f"{item_id}: {'would link' if dry_run else 'match'} {remote}" if remote else f"{item_id}: no unique match")
    return matches


def link(cfg, dry_run=False, platform=None, item_id=None, remote_id=None, url=None, public_at=None):
    if item_id or remote_id:
        return link_manual(cfg, item_id, platform or "youtube", remote_id, url, public_at, dry_run)
    if platform in (None, "youtube"):
        matches = link_youtube(cfg, dry_run)
        if platform == "youtube":
            return matches
    else:
        matches = {}
    if platform in (None, "instagram"):
        matches = {**matches, **{f"{k}:instagram": v for k, v in link_instagram(cfg, dry_run).items()}}
    if platform in (None, "tiktok"):
        print("tiktok: automatic title matching needs a public video list; "
              "pass --item and --remote with the video id from the TikTok app", flush=True)
    return matches
