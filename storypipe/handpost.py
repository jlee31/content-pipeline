"""Hand-post logging and a consistency check across uploads, published.json, and posted.txt."""
import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from storypipe import db, publication, snapshots
from storypipe.config import mark_posted, write_json

PLATFORMS = ("youtube", "tiktok", "instagram")
TRACKING_NAME = "post-tracking.json"
TODO_NAME = "handpost-todo.json"

YOUTUBE_ID = re.compile(r"^[A-Za-z0-9_-]{6,}$")


def intended_platforms(cfg):
    listed = (cfg.get("publish") or {}).get("intended")
    if listed:
        return [p for p in listed if p in PLATFORMS]
    platforms = ["youtube", "tiktok"]
    if os.getenv("IG_USER_ID") and os.getenv("IG_ACCESS_TOKEN"):
        platforms.append("instagram")
    return platforms


def tracking_path(cfg):
    return Path(cfg["work_dir"]) / TRACKING_NAME


def todo_path(cfg):
    return Path(cfg["work_dir"]) / TODO_NAME


def read_todo(cfg):
    try:
        data = json.loads(todo_path(cfg).read_text())
    except FileNotFoundError:
        return []
    if isinstance(data, dict):
        return list(data.get("ids") or [])
    return list(data)


def write_todo(cfg, ids):
    todo_path(cfg).parent.mkdir(parents=True, exist_ok=True)
    write_json(todo_path(cfg), {"ids": sorted(set(ids))})


def _published(cfg):
    try:
        return publication.read(cfg)
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def recorded_platforms(cfg, item_id):
    found = set()
    for row in db.uploads(cfg, item_id):
        if row.get("remote_id") or row.get("url"):
            found.add(row["platform"])
    for platform, result in (_published(cfg).get(item_id) or {}).items():
        if result.get("id") or result.get("publish_id") or result.get("url"):
            found.add(platform)
    return [p for p in PLATFORMS if p in found]


def missing_platforms(cfg, item_id):
    have = set(recorded_platforms(cfg, item_id))
    return [p for p in intended_platforms(cfg) if p not in have]


def extract_remote_id(platform, url):
    if not url:
        return ""
    parsed = urlparse(url.strip())
    host = (parsed.netloc or "").lower()
    path = parsed.path or ""
    if platform == "youtube":
        if host.endswith("youtu.be"):
            return path.strip("/").split("/")[0]
        query = parse_qs(parsed.query).get("v", [""])[0]
        if query:
            return query
        parts = [p for p in path.split("/") if p]
        if parts and parts[0] in {"shorts", "embed", "live"} and len(parts) > 1:
            return parts[1]
        if parts:
            return parts[-1]
    if platform == "tiktok":
        parts = [p for p in path.split("/") if p]
        if "video" in parts:
            i = parts.index("video")
            if i + 1 < len(parts):
                return parts[i + 1]
        if parts:
            return parts[-1]
    if platform == "instagram":
        parts = [p for p in path.split("/") if p]
        if parts and parts[0] in {"reel", "reels", "p", "tv"} and len(parts) > 1:
            return parts[1]
        if parts:
            return parts[-1]
    return path.strip("/")


def default_url(platform, remote_id):
    if platform == "youtube":
        return f"https://youtu.be/{remote_id}"
    if platform == "tiktok":
        return f"https://www.tiktok.com/@/video/{remote_id}"
    if platform == "instagram":
        return f"https://www.instagram.com/reel/{remote_id}/"
    return ""


def utc_time(at):
    """An ISO time as UTC; one without an offset is local. Rejects anything else, because the snapshot's
    public time can't be corrected once written."""
    if not (at or "").strip():
        return db.now()
    try:
        return datetime.fromisoformat(at.strip()).astimezone(timezone.utc).isoformat(timespec="seconds")
    except ValueError:
        raise SystemExit(f"public time must be ISO 8601, e.g. 2026-12-24T18:00:00Z (got '{at}')") from None


def record(cfg, item_id, platform, url="", remote_id="", at=None, by=None):
    platform = (platform or "").strip().lower()
    if platform not in PLATFORMS:
        raise SystemExit("hand-post needs a platform: youtube, tiktok, or instagram")
    url = (url or "").strip()
    remote_id = (remote_id or "").strip()
    if url and not remote_id:
        remote_id = extract_remote_id(platform, url)
    if remote_id and not url:
        url = default_url(platform, remote_id)
    if not url and not remote_id:
        raise SystemExit("hand-post needs a URL or remote id")
    if platform == "youtube" and remote_id and not YOUTUBE_ID.match(remote_id):
        raise SystemExit(f"youtube remote id looks invalid: {remote_id}")
    who = (by or os.getenv("STORYPIPE_POSTED_BY") or os.getenv("USER") or "unknown").strip()
    public_at = utc_time(at)
    payload = {
        "id": remote_id,
        "url": url,
        "privacy": "public",
        "method": "hand",
        "posted_by": who,
        "public_at": public_at,
        "at": public_at,
    }
    with publication.locked(cfg) as log:
        result = publication.record(cfg, log, item_id, platform, payload)
    todo = [i for i in read_todo(cfg) if i != item_id or missing_platforms(cfg, item_id)]
    write_todo(cfg, todo)
    maybe_finish(cfg, item_id)
    sync_tracking(cfg)
    return result


def forget(cfg, item_id, platform):
    """Forget a post that was deleted on the platform, so `upload` posts the video again instead of skipping it.
    Even with other receipts, forgetting one platform reopens the item. Returns what was on record."""
    platform = (platform or "").strip().lower()
    if platform not in PLATFORMS:
        raise SystemExit("unpost needs a platform: youtube, tiktok, or instagram")
    with publication.locked(cfg) as log:
        entry = log.get(item_id) or {}
        prior = entry.pop(platform, None)
        if prior is not None:
            if not entry:
                log.pop(item_id)
            publication.write(cfg, log)
        # Inside the lock: the database re-imports published.json, so both must change together.
        row = db.forget_upload(cfg, item_id, platform)
        if prior is None and row is None:
            raise SystemExit(f"{item_id} has no {platform} upload on record")
        posted_file = Path(cfg["posted_file"])
        if posted_file.exists():
            ids = posted_file.read_text().split()
            if item_id in ids:
                publication.replace_text(posted_file, "".join(f"{i}\n" for i in ids if i != item_id))
        if any(i["id"] == item_id and i["status"] == "posted" for i in db.items(cfg)):
            rendered = (Path(cfg["review_dir"]) / f"{item_id}.mp4").exists()
            db.set_status(cfg, item_id, "rendered" if rendered else "draft")
        sync_tracking(cfg)
    return prior or {"id": row["remote_id"], "url": row["url"]}


def flag_missing(cfg, ids):
    """Mark ids as posted with details missing. The draft can be edited before the platforms are logged, so
    save the creative fields now; the snapshot is written from them later."""
    flagged = []
    todo = set(read_todo(cfg))
    for item_id in ids:
        if item_id in todo:
            continue
        snapshots.freeze_creative(cfg, item_id)
        todo.add(item_id)
        flagged.append(item_id)
    write_todo(cfg, todo)
    sync_tracking(cfg)
    return flagged


def maybe_finish(cfg, item_id):
    with publication.locked(cfg):
        return _finish_locked(cfg, item_id)


def _finish_locked(cfg, item_id):
    if missing_platforms(cfg, item_id):
        return False
    if not (Path(cfg["review_dir"]) / f"{item_id}.mp4").exists() and item_id not in (
            set(cfg["posted_file"].read_text().split()) if Path(cfg["posted_file"]).exists() else set()):
        # already cleaned up, still keep tracking in sync
        sync_tracking(cfg)
        return True
    mark_posted(cfg, [item_id])
    todo = [i for i in read_todo(cfg) if i != item_id]
    write_todo(cfg, todo)
    sync_tracking(cfg)
    return True


def item_tracking(cfg, item_id):
    recorded = recorded_platforms(cfg, item_id)
    missing = missing_platforms(cfg, item_id)
    details_missing = item_id in set(read_todo(cfg)) and bool(missing)
    posts = {}
    published = _published(cfg).get(item_id) or {}
    uploads = {row["platform"]: row for row in db.uploads(cfg, item_id)}
    for platform in PLATFORMS:
        src = published.get(platform) or {}
        row = uploads.get(platform) or {}
        if not src and not row:
            continue
        posts[platform] = {
            "id": src.get("id") or src.get("publish_id") or row.get("remote_id"),
            "url": src.get("url") or row.get("url"),
            "method": src.get("method") or row.get("method"),
            "posted_by": src.get("posted_by") or row.get("posted_by"),
            "at": src.get("at") or src.get("public_at") or row.get("public_at") or row.get("at"),
        }
    return {
        "recorded": recorded,
        "missing": missing,
        "details_missing": details_missing,
        "posts": posts,
    }


def review_ids(cfg):
    review = Path(cfg["review_dir"])
    if not review.exists():
        return []
    return sorted(f.stem for f in review.glob("*.mp4"))


def sync_tracking(cfg):
    posted = set()
    posted_file = Path(cfg["posted_file"])
    if posted_file.exists():
        posted = set(posted_file.read_text().split())
    ids = set(review_ids(cfg)) | posted | set(read_todo(cfg)) | set(_published(cfg)) | {
        row["item_id"] for row in db.uploads(cfg)}
    items = {item_id: item_tracking(cfg, item_id) for item_id in sorted(ids)}
    todo = [item_id for item_id, info in items.items()
            if info["details_missing"] or (item_id in set(review_ids(cfg)) and info["missing"] and info["recorded"])]
    payload = {
        "intended": intended_platforms(cfg),
        "todo": todo,
        "items": items,
    }
    tracking_path(cfg).parent.mkdir(parents=True, exist_ok=True)
    write_json(tracking_path(cfg), payload)
    return payload


def check(cfg):
    db_path = Path(cfg["work_dir"]) / "pipeline.db"
    published = _published(cfg)
    posted_file = Path(cfg["posted_file"])
    posted = set(posted_file.read_text().split()) if posted_file.exists() else set()
    uploads = db.uploads(cfg)
    empty = not uploads and not published and not posted and not db_path.is_file()
    if empty or (not uploads and not published and not posted):
        return {
            "empty": True,
            "summary": "local DB is empty: no uploads, published.json entries, or posted.txt ids",
            "mismatches": [],
        }

    mismatches = []
    upload_keys = {(row["item_id"], row["platform"]): row for row in uploads}
    published_keys = {(item_id, platform)
                      for item_id, platforms in published.items()
                      for platform in platforms}

    for item_id, platform in sorted(upload_keys.keys() - published_keys):
        mismatches.append(f"{item_id}: {platform} upload is in SQLite but missing from published.json")
    for item_id, platform in sorted(published_keys - upload_keys.keys()):
        mismatches.append(f"{item_id}: {platform} is in published.json but missing from SQLite uploads")

    uploaded_ids = {item_id for item_id, _ in upload_keys} | set(published)
    for item_id in sorted(uploaded_ids - posted):
        platforms = recorded_platforms(cfg, item_id)
        missing = missing_platforms(cfg, item_id)
        if platforms and missing:
            mismatches.append(
                f"{item_id}: recorded {', '.join(platforms)} but not in posted.txt "
                f"(still missing {', '.join(missing)})")
        elif platforms and not missing:
            mismatches.append(f"{item_id}: every intended platform is recorded but the id is missing from posted.txt")
        elif platforms:
            mismatches.append(f"{item_id}: has uploads ({', '.join(platforms)}) but is not in posted.txt")

    for item_id in sorted(posted):
        platforms = recorded_platforms(cfg, item_id)
        if not platforms:
            mismatches.append(f"{item_id}: in posted.txt with no platform URL or remote id recorded")
        else:
            missing = missing_platforms(cfg, item_id)
            if missing:
                mismatches.append(
                    f"{item_id}: in posted.txt but missing {', '.join(missing)}")

    for item_id in read_todo(cfg):
        mismatches.append(f"{item_id}: posted with details missing")

    summary = ("stores agree" if not mismatches
               else f"{len(mismatches)} mismatch{'es' if len(mismatches) != 1 else ''}")
    return {"empty": False, "summary": summary, "mismatches": mismatches}


def format_check(report):
    lines = [report["summary"]]
    lines.extend(f"  {row}" for row in report["mismatches"])
    return "\n".join(lines)
