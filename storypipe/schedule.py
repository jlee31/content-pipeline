"""`schedule`: give every `rendered` story a spaced-out YouTube publishAt slot, capped at
publish.daily_cap per day (default 10), so uploads don't land in a burst. Safe to re-run — stories already
`scheduled`/`posted` count against their target day's cap, so repeated runs never double-book a slot.

TikTok stays fully manual (`upload <id> --tt`): this command only ever calls upload_youtube, and never
marks an item posted or touches review/, so the video is still there for you to TikTok-upload by hand.
Only story-kind items are scheduled; memes and leet videos have their own, separate upload path."""
from datetime import datetime, timedelta, timezone

from storypipe import db, publish
from storypipe.config import read_json, write_json

DEFAULTS = {"daily_cap": 10, "window": ["09:00", "21:00"]}


def settings(cfg):
    return {**DEFAULTS, **(cfg.get("publish") or {})}


def now():
    return datetime.now(timezone.utc)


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


def _scheduled_count(log, story_ids, date_str):
    """How many of these stories already have a YouTube publish_at falling on date_str."""
    return sum(1 for iid in story_ids
               if log.get(iid, {}).get("youtube", {}).get("publish_at", "").startswith(date_str))


def run(cfg):
    """Assigns each `rendered` story its slot and uploads it to YouTube with that publishAt. Returns the
    list of (item_id, publish_at) it scheduled this run."""
    opts = settings(cfg)
    story_ids = {r["id"] for r in db.items(cfg) if r["kind"] == "story"}
    todo = [r for r in db.items(cfg, status="rendered") if r["id"] in story_ids]
    if not todo:
        return []

    log_path, log = _published_log(cfg)
    day = now()
    date_str = day.date().isoformat()
    count = _scheduled_count(log, story_ids, date_str)

    scheduled = []
    for row in todo:
        if count >= opts["daily_cap"]:
            day = day + timedelta(days=1)
            date_str = day.date().isoformat()
            count = _scheduled_count(log, story_ids, date_str)
        slot = _slot(opts, day, count)
        publish_at = slot.strftime("%Y-%m-%dT%H:%M:%SZ")

        result = publish.upload_youtube(cfg, row["id"], publish_at)
        entry = log.setdefault(row["id"], {})
        entry["youtube"] = {**result, "at": db.now()}
        write_json(log_path, log)
        db.record_upload(cfg, row["id"], "youtube", entry["youtube"])
        db.set_status(cfg, row["id"], "scheduled")

        scheduled.append((row["id"], publish_at))
        count += 1
    return scheduled
