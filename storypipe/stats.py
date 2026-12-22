"""Daily YouTube snapshots and video-level watch reports for the Storydesk Stats tab."""
import re
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from statistics import mean

from storypipe import db, ingest, meme, publication, publish, voice
from storypipe.clean import human
from storypipe.config import archived_caption, posted

METRICS = ("views", "avg_view_seconds", "avg_view_pct", "engaged_views", "kept_3s")
PLAYBACK_METRICS = "engagedViews,averageViewDuration,averageViewPercentage"


def number(value):
    return int(value) if value is not None else None


def duration(value):
    match = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", value or "")
    if match and any(match.groups()):
        return sum(float(part or 0) * scale for part, scale in zip(match.groups(), (86400, 3600, 60, 1)))
    return None


def upload_accounts(cfg):
    uploads = {u["item_id"]: u for u in db.uploads(cfg) if u["platform"] == "youtube" and u["remote_id"]}
    for item_id, entries in publication.read(cfg).items():
        youtube = entries.get("youtube", {})
        if youtube.get("id"):
            uploads[item_id] = dict(item_id=item_id, remote_id=youtube["id"], at=youtube.get("at"))
    grouped = defaultdict(dict)
    for item_id, upload in uploads.items():
        grouped[publish.yt_account(cfg, item_id)][item_id] = upload
    return grouped


def api_error(error):
    if isinstance(error, SystemExit):
        return str(error)
    status = getattr(getattr(error, "resp", None), "status", None)
    if not status:
        return type(error).__name__
    details = getattr(error, "error_details", [])
    reason = next((d.get("reason") for d in details if isinstance(d, dict) and d.get("reason")), None)
    return f"HTTP {status}" + (f" ({reason})" if reason else "")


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
                               sort="-views", maxResults=200)
            for row in rows:
                playback[row["video"]].append(row)
        except Exception as exc:
            reason = api_error(exc)
            errors.update(dict.fromkeys(batch, reason))
            print(f"  playback report unavailable ({reason})", flush=True)
    return playback, errors


def snapshot(con, item_id, remote, stamp, analytics, remote_id, playback, playback_error):
    day = stamp[:10]
    status = remote.get("status", {})
    privacy = status.get("privacyStatus") if remote else "gone"
    counts = remote.get("statistics", {})
    snippet = remote.get("snippet", {})
    seconds = duration(remote.get("contentDetails", {}).get("duration"))
    row = {
        "item_id": item_id, "day": day, "views": number(counts.get("viewCount")),
        "likes": number(counts.get("likeCount")), "comments": number(counts.get("commentCount")),
        "privacy": privacy, "duration_s": seconds, "pulled_at": stamp,
        "published_at": snippet.get("publishedAt"), "youtube_title": snippet.get("title"),
        "analytics_status": "unavailable" if privacy == "public" else None,
        "avg_view_seconds": None, "avg_view_pct": None, "engaged_views": None, "content_type": None, "kept_3s": None,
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
            print(f"  {item_id}: analytics unavailable ({reason})", flush=True)
    keys = ", ".join(row)
    values = ", ".join("?" for _ in row)
    updates = ", ".join(f"{key}=excluded.{key}" for key in row if key not in ("item_id", "day"))
    with con:
        con.execute(f"INSERT INTO stats ({keys}) VALUES ({values}) ON CONFLICT (item_id, day) DO UPDATE SET {updates}",
                    tuple(row.values()))
        con.execute("DELETE FROM retention WHERE item_id=? AND day=?", (item_id, day))
        con.executemany("INSERT INTO retention VALUES (?, ?, ?, ?)",
                        [(item_id, day, ratio, watch) for ratio, watch in curve])


def pull(cfg, when=None):
    stamp = (when or datetime.now(timezone.utc)).astimezone(timezone.utc).isoformat(timespec="seconds")
    total = 0
    failed = False
    with closing(db.connect(cfg)) as con:
        for account, uploads in upload_accounts(cfg).items():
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
                    video = remote.get(remote_id, {})
                    snapshot(con, item_id, video, stamp, analytics, remote_id,
                             playback.get(remote_id, []), errors.get(remote_id))
                    status = video.get("status", {})
                    published_at = (video.get("snippet") or {}).get("publishedAt")
                    if status.get("privacyStatus") == "public" and published_at:
                        from storypipe import snapshots as publish_snapshots
                        try:
                            publish_snapshots.record_public_time(cfg, item_id, "youtube", published_at)
                        except ValueError:
                            pass
                    total += 1
    print(f"Stored {total} YouTube snapshots.", flush=True)
    return not failed


def features(cfg):
    """Creative features per item. Prefer immutable publish snapshots; fall back to live files."""
    from storypipe import snapshots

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
    for path in cfg["memes_dir"].glob("*.md"):
        try:
            info = meme.parse(path)
        except (OSError, ValueError, SystemExit):
            continue
        if info["id"] in rows:
            continue
        score = info.get("score")
        band = None if score is None else ("70+" if score >= 70 else "55–69" if score >= 55 else "under 55")
        rows[info["id"]] = {"kind": "meme", "score": score, "score_band": band, "feature_source": "live",
                            **{k: info[k] for k in ("title", "caption", "layout", "speed", "audio", "cc")}}
    return rows


def groups(rows):
    dims = ("kind", "voice", "speed", "words", "duration_s", "score_band")
    buckets = {d: defaultdict(list) for d in dims}
    for row in rows:
        if row.get("privacy") != "public":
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


def report(cfg, when=None):
    today = (when or datetime.now(timezone.utc)).astimezone(timezone.utc).date()
    source = features(cfg)
    result = []
    latest = {}
    curves = defaultdict(list)
    with db.reader(cfg) as con:
        if con is not None and db.has_table(con, "stats"):
            con.execute("BEGIN")
            latest = {r["item_id"]: dict(r) for r in con.execute("""
                SELECT s.* FROM stats s WHERE s.day=(SELECT MAX(t.day) FROM stats t WHERE t.item_id=s.item_id)""")}
            if db.has_table(con, "retention"):
                for point in con.execute("""
                    SELECT r.* FROM retention r
                    WHERE r.day=(SELECT MAX(t.day) FROM stats t WHERE t.item_id=r.item_id)
                    ORDER BY r.item_id, r.ratio"""):
                    curves[point["item_id"]].append([point["ratio"], point["watch"]])
    for account, uploads in upload_accounts(cfg).items():
        for item_id, upload in uploads.items():
            row = {"item_id": item_id, **latest.get(item_id, {})}
            row.update(source.get(item_id, {"kind": "leet" if account == "lc" else "unknown"}))
            when_public = row.get("published_at") or upload["at"]
            try:
                age = max(0, (today - datetime.fromisoformat(when_public).astimezone(timezone.utc).date()).days)
            except (TypeError, ValueError):
                age = None
            row.update(account=account, remote_id=upload["remote_id"], age_days=age, retention=curves[item_id])
            result.append(row)
    result.sort(key=lambda i: i["item_id"])
    return {"rows": result, "groups": groups(result),
            "last_pulled": max((r["pulled_at"] for r in result if r.get("pulled_at")), default=None)}


def normalized_title(value):
    return " ".join(re.sub(r"(?<!\S)#shorts\b", "", value or "", flags=re.I).split())


def channel_titles(yt):
    response = yt.channels().list(part="contentDetails", mine=True).execute()
    channels = response.get("items", [])
    if len(channels) != 1:
        raise ValueError("expected one signed-in YouTube channel")
    playlist = channels[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    titles = defaultdict(set)
    token = None
    while True:
        page = yt.playlistItems().list(part="snippet,contentDetails", playlistId=playlist,
                                       maxResults=50, pageToken=token).execute()
        for row in page.get("items", []):
            title = normalized_title(row.get("snippet", {}).get("title"))
            remote = row.get("contentDetails", {}).get("videoId")
            if title and remote:
                titles[title].add(remote)
        token = page.get("nextPageToken")
        if not token:
            return titles


def caption_titles(cfg, item_id, fallback):
    for path in (archived_caption(cfg, item_id), cfg["review_dir"] / f"{item_id}.txt"):
        if path.is_file() and (paragraphs := publish.caption_paragraphs(path.read_text())):
            title = paragraphs[0].replace("\n", " ")
            break
    else:
        title = human(fallback) if fallback else ""
    if not title:
        return set()
    return {normalized_title(t) for t in (title, title[:100], publish.youtube_title(cfg, item_id, title))}


def link(cfg, dry_run=False):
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
    matches = {}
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
                    matches[i] = remote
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
                                   {"id": remote, "url": f"https://youtu.be/{remote}", "method": "hand"})
                db.set_status(cfg, item_id, "posted")
                taken.add(remote)
    for item_id in sorted(pending):
        remote = matches.get(item_id)
        print(f"{item_id}: {'would link' if dry_run else 'match'} {remote}" if remote else f"{item_id}: no unique match")
    return matches
