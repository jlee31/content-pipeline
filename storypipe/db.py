"""Pipeline state in SQLite (work/pipeline.db). Files stay the source of media; this is the source of status.

Statuses: draft -> rendered -> approved -> scheduled -> posted, plus rejected, failed.
"""
import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path

STATUSES = ["draft", "rendered", "approved", "scheduled", "posted", "rejected", "failed"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'story', status TEXT NOT NULL DEFAULT 'draft',
    error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS uploads (
    item_id TEXT NOT NULL, platform TEXT NOT NULL, remote_id TEXT, url TEXT, privacy TEXT, at TEXT,
    PRIMARY KEY (item_id, platform));
CREATE TABLE IF NOT EXISTS stats (
    item_id TEXT NOT NULL, day TEXT NOT NULL, views INTEGER, avg_view_seconds REAL, avg_view_pct REAL,
    likes INTEGER, PRIMARY KEY (item_id, day));
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT NOT NULL, seconds REAL, summary TEXT);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(cfg):
    path = Path(cfg["work_dir"]) / "pipeline.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def _check(status):
    if status not in STATUSES:
        raise ValueError(f"unknown status '{status}' (one of {', '.join(STATUSES)})")


def upsert_item(cfg, item_id, kind="story", status=None):
    """Create the item if new. An existing item keeps its status unless one is given."""
    if status:
        _check(status)
    with closing(connect(cfg)) as con, con:
        con.execute("INSERT OR IGNORE INTO items (id, kind, status, created, updated) VALUES (?, ?, 'draft', ?, ?)",
                    (item_id, kind, now(), now()))
        if status:
            con.execute("UPDATE items SET status=?, updated=? WHERE id=?", (status, now(), item_id))


def set_status(cfg, item_id, status, error=None):
    _check(status)
    upsert_item(cfg, item_id)
    with closing(connect(cfg)) as con, con:
        con.execute("UPDATE items SET status=?, error=?, updated=? WHERE id=?", (status, error, now(), item_id))


def items(cfg, status=None):
    sql, args = "SELECT * FROM items", ()
    if status:
        sql, args = sql + " WHERE status=?", (status,)
    with closing(connect(cfg)) as con:
        return [dict(r) for r in con.execute(sql + " ORDER BY created, id", args)]


def record_upload(cfg, item_id, platform, result):
    upsert_item(cfg, item_id)
    with closing(connect(cfg)) as con, con:
        con.execute("INSERT OR REPLACE INTO uploads (item_id, platform, remote_id, url, privacy, at) VALUES (?,?,?,?,?,?)",
                    (item_id, platform, result.get("id") or result.get("publish_id"), result.get("url"),
                     result.get("privacy"), result.get("at") or now()))


def uploads(cfg, item_id=None):
    sql, args = "SELECT * FROM uploads", ()
    if item_id:
        sql, args = sql + " WHERE item_id=?", (item_id,)
    with closing(connect(cfg)) as con:
        return [dict(r) for r in con.execute(sql, args)]


def import_existing(cfg):
    """One-time (idempotent) import: posted.txt -> posted, output/review/*.mp4 -> rendered, published.json -> uploads.
    Never downgrades an item that already has a later status."""
    known = {i["id"]: i["status"] for i in items(cfg)}
    posted_file = Path(cfg["posted_file"])
    for item_id in (posted_file.read_text().split() if posted_file.exists() else []):
        if known.get(item_id) != "posted":
            upsert_item(cfg, item_id, status="posted")
            known[item_id] = "posted"
    for f in sorted(Path(cfg["review_dir"]).glob("*.mp4")):
        if f.stem not in known:
            kind = "leet" if f.stem.startswith("leet-") else \
                "meme" if (Path(cfg["memes_dir"]) / f"{f.stem}.md").exists() else "story"
            upsert_item(cfg, f.stem, kind=kind, status="rendered")
            known[f.stem] = "rendered"
    log = Path(cfg["work_dir"]) / "published.json"
    for item_id, platforms in (json.loads(log.read_text()) if log.exists() else {}).items():
        for platform, result in platforms.items():
            record_upload(cfg, item_id, platform, result)


def report(cfg):
    rows = items(cfg)
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    lines = ["  ".join(f"{s} {n}" for s, n in counts.items() if n) or "empty"]
    queue = [r for r in rows if r["status"] in ("draft", "rendered", "approved", "scheduled", "failed")]
    lines += [f"  {r['status']:<9} {r['kind']:<5} {r['id']}" + (f"  ({r['error']})" if r["error"] else "") for r in queue]
    return "\n".join(lines)
