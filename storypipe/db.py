"""Pipeline state in SQLite (work/pipeline.db). Files stay the source of media; this is the source of status.

Statuses: draft -> rendered -> approved -> scheduled -> posted, plus rejected, failed.
"""
import json
import sqlite3
import sys
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from storypipe import projects, publication

STATUSES = ["draft", "rendered", "approved", "scheduled", "posted", "rejected", "failed"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'story', status TEXT NOT NULL DEFAULT 'draft',
    error TEXT, created TEXT NOT NULL, updated TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS uploads (
    item_id TEXT NOT NULL, platform TEXT NOT NULL, remote_id TEXT, url TEXT, privacy TEXT, at TEXT,
    method TEXT, posted_by TEXT, public_at TEXT,
    PRIMARY KEY (item_id, platform));
CREATE TABLE IF NOT EXISTS stats (
    item_id TEXT NOT NULL, platform TEXT NOT NULL, snapshot TEXT NOT NULL, day TEXT,
    views INTEGER, avg_view_seconds REAL, avg_view_pct REAL, likes INTEGER, comments INTEGER,
    privacy TEXT, duration_s REAL, pulled_at TEXT, published_at TEXT, youtube_title TEXT,
    engaged_views INTEGER, content_type TEXT, kept_3s REAL, analytics_status TEXT,
    reach INTEGER, shares INTEGER, saves INTEGER, age_hours REAL, public_at TEXT, source TEXT,
    PRIMARY KEY (item_id, platform, snapshot));
CREATE TABLE IF NOT EXISTS runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT, started TEXT NOT NULL, seconds REAL, summary TEXT);
CREATE TABLE IF NOT EXISTS retention (
    item_id TEXT NOT NULL, platform TEXT NOT NULL, snapshot TEXT NOT NULL, ratio REAL, watch REAL,
    PRIMARY KEY (item_id, platform, snapshot, ratio));
"""
# Version 2 statements are listed (not split on ';') so trigger bodies keep their semicolons.
SCHEMA_V2 = [
    """CREATE TABLE IF NOT EXISTS publish_snapshots (
        item_id TEXT NOT NULL, platform TEXT NOT NULL, seq INTEGER NOT NULL,
        kind TEXT, format TEXT, caption_style TEXT, layout TEXT, zoom REAL, speed REAL,
        audio TEXT, mic TEXT, cc TEXT, beats_json TEXT, sfx_json TEXT, reactions_json TEXT,
        duration_s REAL, width INTEGER, height INTEGER,
        source_clip TEXT, source_start REAL, source_end REAL, score INTEGER,
        title TEXT, caption TEXT, hook TEXT, words INTEGER, voice TEXT, bg TEXT, tts TEXT,
        part TEXT, is_long INTEGER,
        generator_mode TEXT, provider TEXT, model TEXT, brief_date TEXT,
        account TEXT, method TEXT, remote_id TEXT, url TEXT, privacy TEXT, publish_at TEXT,
        published_caption TEXT, hashtags_json TEXT, posted_by TEXT,
        captured_at TEXT NOT NULL, backfilled INTEGER NOT NULL DEFAULT 0,
        PRIMARY KEY (item_id, platform, seq))""",
    """CREATE TRIGGER IF NOT EXISTS publish_snapshots_no_update
        BEFORE UPDATE ON publish_snapshots
        BEGIN SELECT RAISE(ABORT, 'publish_snapshots is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS publish_snapshots_no_delete
        BEFORE DELETE ON publish_snapshots
        BEGIN SELECT RAISE(ABORT, 'publish_snapshots is immutable'); END""",
    """CREATE TABLE IF NOT EXISTS publish_public_times (
        item_id TEXT NOT NULL, platform TEXT NOT NULL, seq INTEGER NOT NULL,
        public_at TEXT NOT NULL, recorded_at TEXT NOT NULL,
        PRIMARY KEY (item_id, platform, seq))""",
    """CREATE TRIGGER IF NOT EXISTS publish_public_times_no_update
        BEFORE UPDATE ON publish_public_times
        BEGIN SELECT RAISE(ABORT, 'publish_public_times is immutable'); END""",
    """CREATE TRIGGER IF NOT EXISTS publish_public_times_no_delete
        BEFORE DELETE ON publish_public_times
        BEGIN SELECT RAISE(ABORT, 'publish_public_times is immutable'); END""",
    """CREATE VIEW IF NOT EXISTS publish_snapshots_v AS
        SELECT s.*, p.public_at, p.recorded_at AS public_recorded_at
        FROM publish_snapshots s
        LEFT JOIN publish_public_times p
          ON s.item_id = p.item_id AND s.platform = p.platform AND s.seq = p.seq""",
    """CREATE TABLE IF NOT EXISTS meme_provenance (
        item_id TEXT PRIMARY KEY, mode TEXT NOT NULL,
        provider TEXT, model TEXT, brief_date TEXT, recorded_at TEXT NOT NULL)""",
]
# 3: uploads.method, posted_by, public_at. 4: stats and retention keyed by item + platform + snapshot.
# 5: stats.account, set only for channel videos with no upload record here; their item_id is the video id.
# 6: publish_snapshots.title_pattern, the TITLES.md pattern a clip was posted with.
SCHEMA_VERSION = 6
STATS_COLUMNS = {
    "comments": "INTEGER", "privacy": "TEXT", "duration_s": "REAL", "pulled_at": "TEXT",
    "published_at": "TEXT", "youtube_title": "TEXT", "engaged_views": "INTEGER",
    "content_type": "TEXT", "kept_3s": "REAL", "analytics_status": "TEXT",
    "platform": "TEXT", "snapshot": "TEXT", "reach": "INTEGER", "shares": "INTEGER",
    "saves": "INTEGER", "age_hours": "REAL", "public_at": "TEXT", "source": "TEXT", "day": "TEXT",
    "account": "TEXT",
}
STATS_V2_COLUMNS = (
    "item_id", "platform", "snapshot", "day", "views", "avg_view_seconds", "avg_view_pct", "likes",
    "comments", "privacy", "duration_s", "pulled_at", "published_at", "youtube_title", "engaged_views",
    "content_type", "kept_3s", "analytics_status", "reach", "shares", "saves", "age_hours", "public_at",
    "source",
)
UPLOAD_COLUMNS = {"publish_at": "TEXT", "method": "TEXT", "posted_by": "TEXT", "public_at": "TEXT"}


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _table_columns(con, table):
    return {row["name"] for row in con.execute(f"PRAGMA table_info({table})")}


def _add_columns(con, table, columns):
    existing = _table_columns(con, table)
    for name, kind in columns.items():
        if name not in existing:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {name} {kind}")


def _rebuild_stats(con):
    """Move calendar-day YouTube snapshots onto item + platform + snapshot."""
    columns = _table_columns(con, "stats")
    if not columns or ("platform" in columns and "snapshot" in columns):
        return
    con.execute("ALTER TABLE stats RENAME TO stats_v1")
    for statement in SCHEMA.strip().rstrip(";").split(";"):
        if "TABLE IF NOT EXISTS stats" in statement or "TABLE IF NOT EXISTS retention" in statement:
            con.execute(statement)
    old = [dict(row) for row in con.execute("SELECT * FROM stats_v1")]
    latest = {}
    for row in old:
        snapshot = row.get("day") or "latest"
        values = {name: row.get(name) for name in STATS_V2_COLUMNS}
        values.update(platform="youtube", snapshot=snapshot, day=row.get("day"),
                      source=row.get("source") or "api")
        con.execute(
            f"INSERT OR REPLACE INTO stats ({', '.join(STATS_V2_COLUMNS)}) VALUES ({', '.join('?' for _ in STATS_V2_COLUMNS)})",
            tuple(values[name] for name in STATS_V2_COLUMNS))
        prior = latest.get(row["item_id"])
        if prior is None or (row.get("day") or "") >= (prior.get("day") or ""):
            latest[row["item_id"]] = row
    for item_id, row in latest.items():
        values = {name: row.get(name) for name in STATS_V2_COLUMNS}
        values.update(platform="youtube", snapshot="latest", day=row.get("day"),
                      source=row.get("source") or "api")
        con.execute(
            f"INSERT OR REPLACE INTO stats ({', '.join(STATS_V2_COLUMNS)}) VALUES ({', '.join('?' for _ in STATS_V2_COLUMNS)})",
            tuple(values[name] for name in STATS_V2_COLUMNS))
    if has_table(con, "retention"):
        retention_cols = _table_columns(con, "retention")
        if "platform" not in retention_cols:
            con.execute("ALTER TABLE retention RENAME TO retention_v1")
            con.execute("""CREATE TABLE retention (
                item_id TEXT NOT NULL, platform TEXT NOT NULL, snapshot TEXT NOT NULL, ratio REAL, watch REAL,
                PRIMARY KEY (item_id, platform, snapshot, ratio))""")
            for row in con.execute("SELECT * FROM retention_v1"):
                snapshot = row["day"] if "day" in row.keys() else "latest"
                con.execute("INSERT OR REPLACE INTO retention VALUES (?, 'youtube', ?, ?, ?)",
                            (row["item_id"], snapshot, row["ratio"], row["watch"]))
                latest_day = latest.get(row["item_id"], {}).get("day")
                if latest_day and snapshot == latest_day:
                    con.execute("INSERT OR REPLACE INTO retention VALUES (?, 'youtube', 'latest', ?, ?)",
                                (row["item_id"], row["ratio"], row["watch"]))
            con.execute("DROP TABLE retention_v1")
    con.execute("DROP TABLE stats_v1")


def migrate(con):
    for statement in SCHEMA.strip().rstrip(";").split(";"):
        con.execute(statement)
    _add_columns(con, "uploads", UPLOAD_COLUMNS)
    _rebuild_stats(con)
    _add_columns(con, "stats", STATS_COLUMNS)
    for statement in SCHEMA_V2:
        con.execute(statement)
    _add_columns(con, "publish_snapshots", {"title_pattern": "TEXT"})


def connect(cfg):
    path = Path(cfg["work_dir"]) / "pipeline.db"
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        if con.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
            with con:
                con.execute("BEGIN IMMEDIATE")
                if con.execute("PRAGMA user_version").fetchone()[0] < SCHEMA_VERSION:
                    # Every step skips what is already there, so run them all: branches used version 2 for
                    # different schemas, and a stored 2 doesn't say which one ran.
                    migrate(con)
                    con.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
    except BaseException:
        con.close()
        raise
    return con


@contextmanager
def reader(cfg):
    path = (Path(cfg["work_dir"]) / "pipeline.db").resolve()
    if not path.is_file():
        yield None
        return
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=30)) as con:
        con.row_factory = sqlite3.Row
        yield con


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
    with closing(connect(cfg)) as con, con:
        stamp = now()
        con.execute("""
            INSERT INTO items (id, status, error, created, updated) VALUES (?, ?, ?, ?, ?)
            ON CONFLICT (id) DO UPDATE SET status=excluded.status, error=excluded.error, updated=excluded.updated
            """, (item_id, status, error, stamp, stamp))


def items(cfg, status=None):
    sql, args = "SELECT * FROM items", ()
    if status:
        sql, args = sql + " WHERE status=?", (status,)
    with closing(connect(cfg)) as con:
        return [dict(r) for r in con.execute(sql + " ORDER BY created, id", args)]


def _store_upload(con, item_id, platform, fields, at):
    remote_id, url, privacy, publish_at, method, posted_by, public_at = fields
    con.execute("""
        INSERT INTO uploads (item_id, platform, remote_id, url, privacy, publish_at, at, method, posted_by, public_at)
        VALUES (?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT (item_id, platform) DO UPDATE SET remote_id=excluded.remote_id, url=excluded.url,
            privacy=excluded.privacy, publish_at=excluded.publish_at, at=excluded.at,
            method=excluded.method, posted_by=excluded.posted_by, public_at=excluded.public_at
        """, (item_id, platform, remote_id, url, privacy, publish_at, at, method, posted_by, public_at))


def _upload_fields(result):
    return result.get("id") or result.get("publish_id"), result.get("url"), result.get("privacy"), result.get("publish_at")


def public_at(platform, result):
    """When the post became public, or None if unknown. An API upload's `at` is only the upload time: YouTube
    and TikTok can stay private after it. It is the public time on Instagram, which has no private option,
    and for a TikTok posted as public."""
    immediate = platform == "instagram" or (
        platform == "tiktok" and result.get("privacy") in ("public", "PUBLIC_TO_EVERYONE"))
    return result.get("public_at") or (result.get("at") if immediate else None)


def _upload_store_fields(platform, result):
    return (*_upload_fields(result), result.get("method"), result.get("posted_by"), public_at(platform, result))


def record_upload(cfg, item_id, platform, result):
    with closing(connect(cfg)) as con, con:
        stamp = now()
        con.execute("INSERT OR IGNORE INTO items (id, created, updated) VALUES (?, ?, ?)", (item_id, stamp, stamp))
        _store_upload(con, item_id, platform, _upload_store_fields(platform, result), result.get("at") or stamp)


def forget_upload(cfg, item_id, platform):
    """Delete an item's upload on one platform with its stats and retention, so a new upload starts clean.
    publish_snapshots stay: they are the immutable history. Returns the removed upload row, or None."""
    with closing(connect(cfg)) as con, con:
        row = con.execute("SELECT * FROM uploads WHERE item_id=? AND platform=?", (item_id, platform)).fetchone()
        for table in ("uploads", "stats", "retention"):
            con.execute(f"DELETE FROM {table} WHERE item_id=? AND platform=?", (item_id, platform))
        return dict(row) if row else None


def uploads(cfg, item_id=None):
    sql, args = "SELECT * FROM uploads", ()
    if item_id:
        sql, args = sql + " WHERE item_id=?", (item_id,)
    with reader(cfg) as con:
        if con is None or not has_table(con, "uploads"):
            return []
        return [dict(r) for r in con.execute(sql, args)]


def has_table(con, name):
    return con.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None


def has_meme_files(cfg, item_id):
    """A gameplay clip's draft, or its render folder, which stays after the draft is deleted."""
    return (projects.meme_path(cfg, item_id) is not None
            or (Path(cfg["work_dir"]) / "memes" / item_id).is_dir())


def is_meme(cfg, item_id):
    """Whether an item is a gameplay clip, even after its files are gone. items.kind defaults to 'story', so only
    a 'meme' there means anything."""
    if has_meme_files(cfg, item_id):
        return True
    with reader(cfg) as con:
        return con is not None and any(
            has_table(con, table) and con.execute(f"SELECT 1 FROM {table} WHERE {match} LIMIT 1", (item_id,)).fetchone()
            for table, match in (("items", "id=? AND kind='meme'"), ("meme_provenance", "item_id=?"),
                                 ("publish_snapshots", "item_id=? AND (kind='meme' OR account='gta')")))


def _file_changes(cfg, con):
    """Read the current state and collect any necessary repairs."""
    notices = []
    states, uploads = [], []
    posted_file = Path(cfg["posted_file"])
    review_dir = Path(cfg["review_dir"])
    posted = set(posted_file.read_text().split()) if posted_file.exists() else set()
    videos = {f.stem: f for f in review_dir.glob("*.mp4") if f.is_file()}
    known = {row["id"]: row["status"] for row in con.execute("SELECT id, status FROM items")}
    for item_id in sorted(known.keys() | posted | videos.keys()):
        status = known.get(item_id)
        file_status = status
        if item_id in posted:
            file_status = "posted"
            if item_id in videos:
                notices.append(f"{videos[item_id]} still exists for an ID in {posted_file.name}")
        elif status == "posted":
            notices.append(f"{item_id} is posted in SQLite but missing from {posted_file.name}")
        elif item_id in videos and status in (None, "draft", "failed"):
            file_status = "rendered"
        elif item_id in videos and status == "rejected":
            notices.append(f"{videos[item_id]} still exists for a rejected item")
        elif item_id not in videos and status in ("rendered", "approved", "scheduled"):
            notices.append(f"missing {review_dir / (item_id + '.mp4')} ({status} in SQLite)")
        if file_status != status:
            kind = "leet" if item_id.startswith("leet-") else (
                "meme" if has_meme_files(cfg, item_id) else "story")
            states.append((item_id, kind, file_status))
            notices.append(f"{item_id}: SQLite status updated from {status or 'missing'} to {file_status}")

    log = publication.path(cfg)
    try:
        published = publication.read(cfg)
    except json.JSONDecodeError as exc:
        notices.append(f"could not read {log}: {exc.msg} (line {exc.lineno})")
        return notices, states, uploads
    recorded = {(row["item_id"], row["platform"]): row for row in con.execute("SELECT * FROM uploads")}
    seen = set()
    for item_id, platforms in published.items():
        for platform, result in platforms.items():
            key = item_id, platform
            seen.add(key)
            prior = recorded.get(key)
            fields = _upload_fields(result)
            if prior and prior["remote_id"]:
                if not fields[0]:
                    continue
                if fields[0] == prior["remote_id"] and not fields[-1]:
                    fields = (*fields[:-1], prior["publish_at"])
            at = result.get("at") or (prior["at"] if prior else None) or now()
            extra = _upload_store_fields(platform, result)[len(fields):]
            if prior and fields[0] == prior["remote_id"]:  # same post: keep details the log doesn't have
                extra = tuple(new or prior[k] for new, k in zip(extra, ("method", "posted_by", "public_at")))
            fields = (*fields, *extra)
            if prior is None or (*fields, at) != tuple(prior[k] for k in (
                    "remote_id", "url", "privacy", "publish_at", "method", "posted_by", "public_at", "at")):
                uploads.append((item_id, platform, fields, at))
                notices.append(f"{item_id}: reconciled {platform} upload in SQLite from {log.name}")
    for item_id, platform in sorted(recorded.keys() - seen):
        notices.append(f"{item_id}: {platform} upload in SQLite is missing from {log.name}")
    return notices, states, uploads


def import_existing(cfg):
    """Warn about drift and lock for writing only when a repair is needed."""
    with closing(connect(cfg)) as con:
        notices, states, uploads = _file_changes(cfg, con)
        if not states and not uploads:
            return notices
        with con:
            con.execute("BEGIN IMMEDIATE")
            notices, states, uploads = _file_changes(cfg, con)
            stamp = now()
            for item_id, kind, status in states:
                con.execute("""
                    INSERT INTO items (id, kind, status, created, updated) VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT (id) DO UPDATE SET status=excluded.status, error=NULL, updated=excluded.updated
                    """, (item_id, kind, status, stamp, stamp))
            for item_id, platform, fields, at in uploads:
                con.execute("INSERT OR IGNORE INTO items (id, created, updated) VALUES (?, ?, ?)",
                            (item_id, stamp, stamp))
                _store_upload(con, item_id, platform, fields, at)
    return notices


def check_files(cfg):
    for notice in import_existing(cfg):
        print(f"file state: {notice}", file=sys.stderr, flush=True)


def report(cfg):
    rows = items(cfg)
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    lines = ["  ".join(f"{s} {n}" for s, n in counts.items() if n) or "empty"]
    queue = [r for r in rows if r["status"] in ("draft", "rendered", "approved", "scheduled", "failed")]
    lines += [f"  {r['status']:<9} {r['kind']:<5} {r['id']}" + (f"  ({r['error']})" if r["error"] else "") for r in queue]
    return "\n".join(lines)
