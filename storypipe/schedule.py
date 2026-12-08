"""`schedule`: give every `rendered` story a spaced-out YouTube publishAt slot, capped at
publish.daily_cap per day (default 10), so uploads don't land in a burst. Safe to re-run — stories already
`scheduled`/`posted` count against their target day's cap, so repeated runs never double-book a slot.

TikTok stays fully manual (`upload <id> --tt`): this command only ever calls upload_youtube, and never
marks an item posted or touches output/review/, so the video is still there for you to TikTok-upload by hand.
Only story-kind items are scheduled; memes and leet videos have their own, separate upload path."""
from datetime import datetime, timedelta, timezone

from storypipe import db, publication, publish

DEFAULTS = {"daily_cap": 10, "window": ["09:00", "21:00"]}


def settings(cfg):
    return {**DEFAULTS, **(cfg.get("publish") or {})}


def now():
    """Local, timezone-aware: publish.window is in the host's local time."""
    return datetime.now().astimezone()


def _window(opts, day):
    start_h, start_m = (int(x) for x in opts["window"][0].split(":"))
    end_h, end_m = (int(x) for x in opts["window"][1].split(":"))
    start = day.replace(hour=start_h, minute=start_m, second=0, microsecond=0)
    end = day.replace(hour=end_h, minute=end_m, second=0, microsecond=0)
    return start, end


def _slot(opts, day, index):
    """The index-th (0-based) evenly spaced slot time within day's publish window."""
    start, end = _window(opts, day)
    step = (end - start) / opts["daily_cap"]
    return start + step * index


def _recover_uploads(cfg, log, story_ids):
    """Recover SQLite-only receipts. Ask YouTube for the schedule on old receipts that lack a date."""
    uploads = []
    for upload in db.uploads(cfg):
        if upload["platform"] != "youtube" or not upload["remote_id"] or upload["item_id"] not in story_ids:
            continue
        logged = log.get(upload["item_id"], {}).get("youtube", {})
        if not logged.get("id") or (logged["id"] == upload["remote_id"] and upload["publish_at"] and not logged.get("publish_at")):
            uploads.append(upload)
    unknown = [u for u in uploads if not u["publish_at"]]
    remote = {}
    if unknown:
        try:
            yt = publish.youtube_client(cfg, "stories", interactive=False)
            for start in range(0, len(unknown), 50):
                ids = ",".join(u["remote_id"] for u in unknown[start:start + 50])
                info = yt.videos().list(part="status,snippet", id=ids).execute()
                remote.update((video["id"], video) for video in info.get("items", []))
        except (Exception, SystemExit) as exc:
            raise SystemExit(f"schedule: could not verify existing YouTube uploads: {publish.explain(exc)}") from exc
        missing = [u["item_id"] for u in unknown if not remote.get(u["remote_id"], {}).get("status", {}).get("privacyStatus")]
        if missing:
            raise SystemExit(f"schedule: YouTube did not confirm the status of {', '.join(missing)}")
    for upload in uploads:
        item_id, remote_id = upload["item_id"], upload["remote_id"]
        video = remote.get(remote_id, {})
        status = video.get("status", {})
        privacy = status.get("privacyStatus") or upload["privacy"]
        publish_at = upload["publish_at"] or status.get("publishAt")
        if not publish_at and privacy == "public":
            publish_at = video.get("snippet", {}).get("publishedAt")
        publication.record(cfg, log, item_id, "youtube", {
            "id": remote_id, "url": upload["url"], "at": upload["at"], "privacy": privacy, "publish_at": publish_at})
        print(f"schedule: recovered {item_id} from SQLite ({publish_at or privacy})", flush=True)


def run(cfg):
    """Assigns each `rendered` story its slot and uploads it to YouTube with that publishAt. Returns the
    list of (item_id, publish_at) it scheduled this run."""
    db.check_files(cfg)
    with publication.locked(cfg) as log:
        return _run(cfg, log)


def _run(cfg, log):
    opts = settings(cfg)
    story_ids = {r["id"] for r in db.items(cfg) if r["kind"] == "story"}
    _recover_uploads(cfg, log, story_ids)
    todo = []
    for r in db.items(cfg, status="rendered"):
        if r["id"] not in story_ids:
            continue
        if log.get(r["id"], {}).get("youtube", {}).get("id"):
            db.set_status(cfg, r["id"], "scheduled")
            continue
        if (cfg["review_dir"] / f"{r['id']}.mp4").is_file():
            todo.append(r)
    if not todo:
        return []

    day = now()
    cap = opts["daily_cap"]
    occupied = {}
    for item_id in story_ids:
        at = log.get(item_id, {}).get("youtube", {}).get("publish_at")
        if at:
            slot = datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(day.tzinfo)
            occupied.setdefault(slot.date(), []).append(slot)

    scheduled = []
    index = 0
    for row in todo:
        while True:
            slots = occupied.setdefault(day.date(), [])
            if index >= cap or len(slots) >= cap:
                day = day + timedelta(days=1)
                index = 0
                continue
            slot = _slot(opts, day, index).replace(microsecond=0)
            index += 1
            if slot > now() and slot not in slots:
                break
        publish_at = slot.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        result = publish.upload_youtube(cfg, row["id"], publish_at)
        publication.record(cfg, log, row["id"], "youtube", {**result, "publish_at": publish_at})
        db.set_status(cfg, row["id"], "scheduled")

        scheduled.append((row["id"], publish_at))
        slots.append(slot)
    return scheduled
