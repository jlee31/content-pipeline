"""Access to published.json, shared by uploads, scheduling and stats linking."""
import fcntl
import json
from contextlib import contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile


def path(cfg):
    return Path(cfg["work_dir"]) / "published.json"


def read(cfg):
    try:
        return json.loads(path(cfg).read_text())
    except FileNotFoundError:
        return {}


@contextmanager
def locked(cfg):
    log = path(cfg)
    log.parent.mkdir(parents=True, exist_ok=True)
    with log.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield read(cfg)


def record(cfg, log, item_id, platform, result):
    """Record a successful upload while holding the publication lock."""
    from storypipe import db, snapshots
    from storypipe.config import posted

    result = {"at": db.now(), **result}
    result["method"] = method = result.get("method") or "api"
    prior = log.get(item_id, {}).get(platform) or {}
    if prior.get("id") and prior["id"] == result.get("id"):  # recorded again: keep who posted it, when and where
        result = {**{k: prior[k] for k in ("posted_by", "public_at", "account") if prior.get(k)}, **result}
    posted_by = result.get("posted_by")
    already_posted = item_id in posted(cfg)
    had_receipt = any(row["platform"] == platform and row.get("remote_id")
                      for row in db.uploads(cfg, item_id))
    db.record_upload(cfg, item_id, platform, result)
    # Snapshot before review files can be cleared by mark_posted.
    existing = snapshots.latest_snapshot(cfg, item_id, platform)
    if existing is None:
        # After-the-fact receipts (schedule recover, stats link with no posted freeze)
        # are not publish-time truth.
        backfilled = (already_posted or had_receipt) and snapshots.read_freeze(cfg, item_id) is None
        snapshots.capture(cfg, item_id, platform, method=method, result=result,
                          posted_by=posted_by, backfilled=backfilled)
    elif not existing.get("remote_id") and (result.get("id") or result.get("publish_id")):
        snapshots.fill_upload(cfg, item_id, platform, result, method=method, posted_by=posted_by)
    public_at = db.public_at(platform, result)
    if public_at:
        try:
            snapshots.record_public_time(cfg, item_id, platform, public_at)
        except ValueError:
            pass
    log.setdefault(item_id, {})[platform] = result
    write(cfg, log)
    return result


def write(cfg, log):
    """Replace published.json with log. Call it while holding locked()."""
    replace_text(path(cfg), json.dumps(log, indent=2, ensure_ascii=False))


def replace_text(dest, text):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent, delete=False) as temp:
        try:
            temp.write(text)
            temp.close()
            Path(temp.name).replace(dest)
        finally:
            Path(temp.name).unlink(missing_ok=True)
