"""`schedule`: give every `rendered` story a spaced-out YouTube publishAt slot, capped at
publish.daily_cap per day (default 10), so uploads don't land in a burst. Safe to re-run — stories already
`scheduled`/`posted` count against their target day's cap, so repeated runs never double-book a slot.

TikTok stays fully manual (`upload <id> --tt`): this command only ever calls upload_youtube, and never
marks an item posted or touches output/review/, so the video is still there for you to TikTok-upload by hand.
Only story-kind items are scheduled; memes and leet videos have their own, separate upload path."""
from datetime import datetime, timedelta, timezone

from storypipe import db, publish
from storypipe.config import read_json, write_json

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


def _published_log(cfg):
    path = cfg["work_dir"] / "published.json"
    return path, (read_json(path) if path.exists() else {})


def _scheduled_count(log, story_ids, day):
    """How many of these stories already have a YouTube publish_at on day's (local) date."""
    def on_day(at):
        if not at:
            return False
        return datetime.fromisoformat(at.replace("Z", "+00:00")).astimezone(day.tzinfo).date() == day.date()
    return sum(1 for iid in story_ids if on_day(log.get(iid, {}).get("youtube", {}).get("publish_at")))


def run(cfg):
    """Assigns each `rendered` story its slot and uploads it to YouTube with that publishAt. Returns the
    list of (item_id, publish_at) it scheduled this run."""
    db.check_files(cfg)
    opts = settings(cfg)
    story_ids = {r["id"] for r in db.items(cfg) if r["kind"] == "story"}
    log_path, log = _published_log(cfg)
    youtube_uploads = {u["item_id"] for u in db.uploads(cfg) if u["platform"] == "youtube"}
    todo = []
    for r in db.items(cfg, status="rendered"):
        if r["id"] not in story_ids:
            continue
        if log.get(r["id"], {}).get("youtube"):  # already on YouTube (e.g. TikTok half failed, or re-rendered)
            db.set_status(cfg, r["id"], "scheduled")
            continue
        if r["id"] not in youtube_uploads and (cfg["review_dir"] / f"{r['id']}.mp4").is_file():
            todo.append(r)
    if not todo:
        return []

    day = now()
    cap = opts["daily_cap"]
    count = _scheduled_count(log, story_ids, day)

    scheduled = []
    for row in todo:
        slot = _slot(opts, day, count)
        while count >= cap or slot <= now():  # day full, or this slot already passed
            if count >= cap:
                day = day + timedelta(days=1)
                count = _scheduled_count(log, story_ids, day)
            else:
                count += 1
            slot = _slot(opts, day, count)
        publish_at = slot.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

        result = publish.upload_youtube(cfg, row["id"], publish_at)
        entry = log.setdefault(row["id"], {})
        entry["youtube"] = {**result, "at": db.now()}
        write_json(log_path, log)
        db.record_upload(cfg, row["id"], "youtube", entry["youtube"])
        db.set_status(cfg, row["id"], "scheduled")

        scheduled.append((row["id"], publish_at))
        count += 1
    return scheduled
