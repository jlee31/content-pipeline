"""Immutable publish-time creative metadata for virality analysis (issue #37).

Snapshots are written once when a video is published (API or hand) and never updated or
deleted. Public-time corrections go in publish_public_times; features() reads the join view.
"""
import csv
import json
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

from storypipe import db, ingest, meme, publication, publish, voice
from storypipe.config import ROOT, archived_caption, posted
from storypipe.winners import BRIEFS_DIR

PLATFORMS = ("youtube", "tiktok", "instagram")
MODES = ("legacy", "scout", "hand")

SNAPSHOT_COLUMNS = (
    "item_id", "platform", "seq", "kind", "format", "caption_style", "layout", "zoom", "speed",
    "audio", "mic", "cc", "beats_json", "sfx_json", "reactions_json", "duration_s", "width", "height",
    "source_clip", "source_start", "source_end", "score", "title", "caption", "hook", "words", "voice",
    "bg", "tts", "part", "is_long", "generator_mode", "provider", "model", "brief_date", "account",
    "method", "remote_id", "url", "privacy", "publish_at", "published_caption", "hashtags_json",
    "posted_by", "captured_at", "backfilled",
)


def latest_brief_date():
    """Most recent winners brief date under assets/trending/briefs/, or None.

    assets/trending/manual.md is hand notes for captioning, not a dated brief.
    """
    briefs = sorted(p for p in BRIEFS_DIR.glob("????-??-??.md") if p.is_file())
    return briefs[-1].stem if briefs else None


def set_provenance(cfg, item_id, mode, *, provider=None, model=None, brief_date=None):
    """Record generator mode for a meme draft. First write wins (INSERT OR IGNORE)."""
    if mode not in MODES:
        raise ValueError(f"provenance mode must be one of {', '.join(MODES)}")
    if brief_date is None:
        brief_date = latest_brief_date()
    stamp = db.now()
    with closing(db.connect(cfg)) as con, con:
        con.execute("""
            INSERT OR IGNORE INTO meme_provenance
                (item_id, mode, provider, model, brief_date, recorded_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """, (item_id, mode, provider, model, brief_date, stamp))
    return get_provenance(cfg, item_id)


def get_provenance(cfg, item_id):
    with db.reader(cfg) as con:
        if con is None or not db.has_table(con, "meme_provenance"):
            return None
        row = con.execute("SELECT * FROM meme_provenance WHERE item_id=?", (item_id,)).fetchone()
        return dict(row) if row else None


def _rel(path):
    path = Path(path)
    try:
        return str(path.resolve().relative_to(ROOT)) if path.is_absolute() else str(path)
    except ValueError:
        return str(path)


def _json_list(rows):
    return json.dumps(rows, ensure_ascii=False)


def creative_from_meme(info):
    return {
        "kind": "meme",
        "format": info.get("format") or None,
        "caption_style": info.get("caption_style"),
        "layout": info.get("layout"),
        "zoom": info.get("zoom"),
        "speed": info.get("speed"),
        "audio": info.get("audio"),
        "mic": info.get("mic"),
        "cc": info.get("cc") or None,
        "beats_json": _json_list([[a, b, t] for a, b, t in info.get("beats", [])]),
        "sfx_json": _json_list([[t, Path(p).name] for t, p in info.get("sfx", [])]),
        "reactions_json": _json_list([[a, b, Path(p).name] for a, b, p in info.get("reactions", [])]),
        "duration_s": info.get("duration"),
        "source_clip": _rel(info["clip"]) if info.get("clip") else None,
        "source_start": info.get("start"),
        "source_end": info.get("end"),
        "score": info.get("score"),
        "title": info.get("title"),
        "caption": info.get("caption"),
    }


def creative_from_story(cfg, story):
    tts = cfg["tts"]
    words = len(((story.get("hook") or story.get("title") or "") + " " + (story.get("body") or "")).split())
    return {
        "kind": "story",
        "title": story.get("title"),
        "hook": story.get("hook"),
        "words": words,
        "voice": voice.resolve_voice(cfg, story.get("voice")),
        "speed": story.get("speed") or tts["playback"],
        "bg": story.get("bg") or "default",
        "tts": story.get("tts") or tts["backend"],
        "part": story.get("part"),
        "is_long": 1 if story.get("length") else 0,
    }


def _item_kind(cfg, item_id):
    try:
        for row in db.items(cfg):
            if row["id"] == item_id:
                return row.get("kind")
    except Exception:
        return None
    return None


def freeze_path(cfg, item_id):
    return Path(cfg["work_dir"]) / "publish-freeze" / f"{item_id}.json"


def read_freeze(cfg, item_id):
    path = freeze_path(cfg, item_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def freeze_creative(cfg, item_id):
    """Save publish-time creative and caption before review files or meme drafts can change.

    Used when `posted` cannot yet write a platform snapshot (Storydesk MARK POSTED with no
    known platform). Later `stats link` / capture reads this freeze instead of live files.
    """
    existing = read_freeze(cfg, item_id)
    if existing:
        return freeze_path(cfg, item_id)
    creative = gather_creative(cfg, item_id, live=True)
    caption_text = None
    for path in (cfg["review_dir"] / f"{item_id}.txt", archived_caption(cfg, item_id)):
        if path.is_file():
            try:
                caption_text = path.read_text()
            except OSError:
                continue
            if caption_text:
                break
    dest = freeze_path(cfg, item_id)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps({"creative": creative, "caption_text": caption_text},
                               ensure_ascii=False, indent=2))
    return dest


def gather_creative(cfg, item_id, *, live=False):
    """Build creative fields from the live source file, a posted freeze, or a stub if it's gone."""
    if not live:
        frozen = read_freeze(cfg, item_id)
        creative = (frozen or {}).get("creative")
        if isinstance(creative, dict) and creative.get("kind"):
            return creative
    memes_dir = cfg.get("memes_dir")
    if memes_dir:
        meme_path = Path(memes_dir) / f"{item_id}.md"
        if meme_path.is_file():
            try:
                return creative_from_meme(meme.parse(meme_path))
            except (OSError, ValueError, SystemExit):
                pass
    scripts_dir = cfg.get("scripts_dir")
    if scripts_dir:
        for path in sorted(Path(scripts_dir).glob("*")):
            if not path.is_file() or path.suffix.lower() not in {".md", ".txt"}:
                continue
            try:
                story = ingest.from_text(path)
            except (OSError, ValueError):
                continue
            if story["id"] == item_id:
                return creative_from_story(cfg, story)
    if item_id.startswith("leet-"):
        return {"kind": "leet", "title": item_id}
    # items.kind defaults to 'story', so only trust an explicit meme/leet row after files are gone.
    kind = _item_kind(cfg, item_id)
    if kind in ("meme", "leet"):
        return {"kind": kind, "title": item_id}
    if get_provenance(cfg, item_id):
        return {"kind": "meme", "title": item_id}
    return {"kind": "unknown"}


def _review_dimensions(cfg, item_id):
    video = cfg["review_dir"] / f"{item_id}.mp4"
    if video.is_file():
        try:
            return meme.src_size(video)
        except (OSError, subprocess.SubprocessError, ValueError, subprocess.CalledProcessError):
            pass
    v = cfg.get("video") or {}
    w, h = v.get("width"), v.get("height")
    return (int(w) if w else None, int(h) if h else None)


def _caption_from_text(text, platform):
    paras = publish.caption_paragraphs(text)
    if not paras:
        return None, []
    title = paras[0].replace("\n", " ")
    tags = [w.lstrip("#") for p in paras[1:] for w in p.split() if w.startswith("#")]
    if platform == "instagram":
        caption = (f"{title.replace(' #Shorts', '')} " + " ".join(f"#{t}" for t in tags[:30])).strip()[:2200]
    else:
        caption = (f"{title} " + " ".join(f"#{t}" for t in tags)).strip()[:2200]
    return caption, tags


def _published_caption_fields(cfg, item_id, platform, result):
    caption = result.get("caption") or result.get("published_caption")
    tags = result.get("tags") or result.get("hashtags")
    if caption is None:
        frozen = read_freeze(cfg, item_id) or {}
        if frozen.get("caption_text"):
            try:
                caption, tags = _caption_from_text(frozen["caption_text"], platform)
            except ValueError:
                caption = None
        if caption is None:
            review = cfg["review_dir"] / f"{item_id}.txt"
            archive = archived_caption(cfg, item_id)
            for path in (review, archive):
                if not path.is_file():
                    continue
                try:
                    caption, tags = _caption_from_text(path.read_text(), platform)
                except (OSError, ValueError):
                    continue
                if caption:
                    break
    if isinstance(tags, str):
        tags = [t.lstrip("#") for t in tags.split() if t]
    return caption, (list(tags) if tags else [])


def _account_for(cfg, item_id, platform, kind=None):
    if platform == "youtube":
        if item_id.startswith("leet-") or kind == "leet":
            return "lc"
        memes_dir = cfg.get("memes_dir")
        if kind == "meme" or (memes_dir and (Path(memes_dir) / f"{item_id}.md").exists()):
            return "gta"
        if get_provenance(cfg, item_id) or _item_kind(cfg, item_id) == "meme":
            return "gta"
        return "stories"
    if platform == "tiktok":
        return (cfg.get("publish") or {}).get("tiktok", {}).get("account") or "tiktok"
    if platform == "instagram":
        return (cfg.get("publish") or {}).get("instagram", {}).get("account") or "instagram"
    return platform


def infer_method(cfg, item_id, platform, result=None, default="hand"):
    """API unless a YouTube receipt looks like an older stats.link row (id, no privacy)."""
    result = result or {}
    if result.get("method") in ("api", "hand"):
        return result["method"]
    pub = publication.read(cfg).get(item_id, {}).get(platform) or {}
    if pub.get("method") in ("api", "hand"):
        return pub["method"]
    if result.get("privacy") or pub.get("privacy"):
        return "api"
    for row in db.uploads(cfg, item_id):
        if row["platform"] == platform and row.get("privacy"):
            return "api"
    has_id = bool(result.get("id") or result.get("publish_id") or pub.get("id") or pub.get("publish_id"))
    if not has_id:
        has_id = any(row["platform"] == platform and row.get("remote_id") for row in db.uploads(cfg, item_id))
    # stats.link only records YouTube, and those older rows have an id with no privacy/method.
    # TikTok and Instagram API uploads never store privacy, so an id there is an API receipt.
    if has_id:
        return "hand" if platform == "youtube" else "api"
    return default


def next_seq(con, item_id, platform):
    row = con.execute(
        "SELECT COALESCE(MAX(seq), 0) FROM publish_snapshots WHERE item_id=? AND platform=?",
        (item_id, platform)).fetchone()
    return int(row[0]) + 1


def has_snapshot(cfg, item_id, platform=None):
    with db.reader(cfg) as con:
        if con is None or not db.has_table(con, "publish_snapshots"):
            return False
        if platform:
            return con.execute(
                "SELECT 1 FROM publish_snapshots WHERE item_id=? AND platform=? LIMIT 1",
                (item_id, platform)).fetchone() is not None
        return con.execute(
            "SELECT 1 FROM publish_snapshots WHERE item_id=? LIMIT 1", (item_id,)).fetchone() is not None


def capture(cfg, item_id, platform, *, method="api", result=None, posted_by=None,
            at=None, backfilled=False, force_seq=None):
    """Insert one immutable snapshot for item × platform. Returns the row dict.

    Re-posting inserts a new seq; never overwrites an existing row.
    """
    if platform not in PLATFORMS:
        raise ValueError(f"unknown platform '{platform}'")
    result = dict(result or {})
    creative = gather_creative(cfg, item_id)
    prov = get_provenance(cfg, item_id) or {}
    width, height = _review_dimensions(cfg, item_id)
    published_caption, hashtags = _published_caption_fields(cfg, item_id, platform, result)
    stamp = at or result.get("at") or db.now()
    fields = {col: None for col in SNAPSHOT_COLUMNS}
    fields.update(creative)
    fields.update(
        item_id=item_id,
        platform=platform,
        kind=creative.get("kind") or ("leet" if item_id.startswith("leet-") else "unknown"),
        generator_mode=prov.get("mode"),
        provider=prov.get("provider"),
        model=prov.get("model"),
        brief_date=prov.get("brief_date"),
        account=_account_for(cfg, item_id, platform, kind=creative.get("kind")),
        method=method,
        remote_id=result.get("id") or result.get("publish_id") or result.get("remote_id"),
        url=result.get("url"),
        privacy=result.get("privacy"),
        publish_at=result.get("publish_at"),
        published_caption=published_caption,
        hashtags_json=_json_list(hashtags) if hashtags else None,
        posted_by=posted_by or result.get("posted_by"),
        captured_at=stamp,
        backfilled=1 if backfilled else 0,
        width=width,
        height=height,
    )
    with closing(db.connect(cfg)) as con, con:
        seq = force_seq if force_seq is not None else next_seq(con, item_id, platform)
        fields["seq"] = seq
        cols = ", ".join(SNAPSHOT_COLUMNS)
        placeholders = ", ".join("?" for _ in SNAPSHOT_COLUMNS)
        try:
            con.execute(f"INSERT INTO publish_snapshots ({cols}) VALUES ({placeholders})",
                        tuple(fields[c] for c in SNAPSHOT_COLUMNS))
        except sqlite3.IntegrityError:
            return None
        row = con.execute(
            "SELECT * FROM publish_snapshots WHERE item_id=? AND platform=? AND seq=?",
            (item_id, platform, seq)).fetchone()
        captured = dict(row) if row else None
    # YouTube publishedAt comes from stats.pull. Recording the local upload clock here
    # would freeze the wrong public time because publish_public_times is write-once.
    if captured and platform == "instagram":
        try:
            record_public_time(cfg, item_id, platform, stamp, seq=seq)
        except ValueError:
            pass
    return captured


def latest_snapshot(cfg, item_id, platform):
    with db.reader(cfg) as con:
        if con is None or not db.has_table(con, "publish_snapshots"):
            return None
        row = con.execute(
            """SELECT * FROM publish_snapshots WHERE item_id=? AND platform=?
               ORDER BY seq DESC LIMIT 1""",
            (item_id, platform)).fetchone()
        return dict(row) if row else None


def fill_upload(cfg, item_id, platform, result, *, method=None, posted_by=None):
    """Append a new seq that copies frozen creative fields and fills missing upload identity.

    Snapshots cannot be updated. Used when `posted` froze creative before `stats link` knew the remote id.
    """
    prev = latest_snapshot(cfg, item_id, platform)
    if not prev:
        return capture(cfg, item_id, platform, method=method or "hand", result=result, posted_by=posted_by)
    remote = result.get("id") or result.get("publish_id") or result.get("remote_id")
    if not remote or prev.get("remote_id"):
        return None
    fields = {col: prev.get(col) for col in SNAPSHOT_COLUMNS}
    fields.update(
        remote_id=remote,
        url=result.get("url") or prev.get("url"),
        privacy=result.get("privacy") or prev.get("privacy"),
        publish_at=result.get("publish_at") or prev.get("publish_at"),
        method=prev.get("method") or method or "hand",
        posted_by=posted_by or prev.get("posted_by") or result.get("posted_by"),
        captured_at=prev.get("captured_at") or db.now(),
    )
    with closing(db.connect(cfg)) as con, con:
        seq = next_seq(con, item_id, platform)
        fields["seq"] = seq
        cols = ", ".join(SNAPSHOT_COLUMNS)
        placeholders = ", ".join("?" for _ in SNAPSHOT_COLUMNS)
        con.execute(f"INSERT INTO publish_snapshots ({cols}) VALUES ({placeholders})",
                    tuple(fields[c] for c in SNAPSHOT_COLUMNS))
        row = con.execute(
            "SELECT * FROM publish_snapshots WHERE item_id=? AND platform=? AND seq=?",
            (item_id, platform, seq)).fetchone()
        filled = dict(row) if row else None
        prior_at = None
        prior = con.execute(
            "SELECT public_at FROM publish_public_times WHERE item_id=? AND platform=? AND seq=?",
            (item_id, platform, prev["seq"])).fetchone()
        prior_at = prior["public_at"] if prior else None
    if filled and prior_at:
        try:
            record_public_time(cfg, item_id, platform, prior_at, seq=seq)
        except ValueError:
            pass
    elif filled and platform == "instagram":
        try:
            record_public_time(cfg, item_id, platform, result.get("at") or db.now(), seq=seq)
        except ValueError:
            pass
    return filled


def record_public_time(cfg, item_id, platform, public_at, *, seq=None):
    """Write-once public timestamp for an existing snapshot (e.g. private → public)."""
    with closing(db.connect(cfg)) as con, con:
        if seq is None:
            row = con.execute(
                "SELECT MAX(seq) AS seq FROM publish_snapshots WHERE item_id=? AND platform=?",
                (item_id, platform)).fetchone()
            if not row or row["seq"] is None:
                raise ValueError(f"no snapshot for {item_id}/{platform}")
            seq = row["seq"]
        try:
            con.execute("""
                INSERT INTO publish_public_times (item_id, platform, seq, public_at, recorded_at)
                VALUES (?, ?, ?, ?, ?)
                """, (item_id, platform, seq, public_at, db.now()))
        except sqlite3.IntegrityError:
            return False
    return True


def list_snapshots(cfg, item_id=None):
    with db.reader(cfg) as con:
        if con is None or not db.has_table(con, "publish_snapshots"):
            return []
        sql, args = "SELECT * FROM publish_snapshots_v", ()
        if item_id:
            sql, args = sql + " WHERE item_id=?", (item_id,)
        sql += " ORDER BY item_id, platform, seq"
        return [dict(r) for r in con.execute(sql, args)]


def _feature_row(data):
    score = data.get("score")
    band = None if score is None else ("70+" if score >= 70 else "55–69" if score >= 55 else "under 55")
    out = {"kind": data.get("kind") or "unknown", "feature_source": "snapshot",
           "score": score, "score_band": band}
    # duration_s stays on the snapshot for analysis; stats.report keeps YouTube's measured length.
    for key in ("title", "caption", "layout", "speed", "audio", "cc", "hook", "words", "voice",
                "bg", "tts", "part", "format", "caption_style", "zoom", "mic",
                "generator_mode", "provider", "model", "brief_date"):
        if data.get(key) is not None:
            out[key] = data[key]
    if data.get("is_long") is not None:
        out["long"] = bool(data["is_long"])
    if data.get("beats_json"):
        try:
            out["beats"] = json.loads(data["beats_json"])
        except json.JSONDecodeError:
            pass
    return out


def snapshot_features(cfg, prefer="youtube"):
    """Latest snapshot creative fields per item_id. Prefer the YouTube row used by stats.report."""
    rows = {}
    fallback = {}
    with db.reader(cfg) as con:
        if con is None or not db.has_table(con, "publish_snapshots"):
            return rows
        for row in con.execute("""
            SELECT * FROM publish_snapshots_v s
            WHERE seq = (SELECT MAX(t.seq) FROM publish_snapshots t
                         WHERE t.item_id=s.item_id AND t.platform=s.platform)
            ORDER BY item_id, platform
            """):
            data = dict(row)
            item_id = data["item_id"]
            feat = _feature_row(data)
            if data["platform"] == prefer:
                rows[item_id] = feat
            elif item_id not in fallback:
                fallback[item_id] = feat
    for item_id, feat in fallback.items():
        rows.setdefault(item_id, feat)
    return rows


def known_publish_platforms(cfg, item_id):
    platforms = set()
    for row in db.uploads(cfg, item_id):
        if row.get("platform"):
            platforms.add(row["platform"])
    for platform in publication.read(cfg).get(item_id, {}):
        platforms.add(platform)
    return sorted(platforms)


def _upload_result(cfg, item_id, platform):
    result = {}
    for row in db.uploads(cfg, item_id):
        if row["platform"] == platform:
            result = {"id": row.get("remote_id"), "url": row.get("url"),
                      "privacy": row.get("privacy"), "publish_at": row.get("publish_at"),
                      "at": row.get("at")}
            break
    pub = publication.read(cfg).get(item_id, {}).get(platform) or {}
    return {**result, **pub}


def capture_for_posted(cfg, item_ids, *, platforms=None, by=None, at=None, method=None):
    """Capture snapshots before review files are deleted. Skips platforms that already have one.

    Does not invent a YouTube row when no platform is known. Pass --platform on hand posts.
    """
    written = []
    for item_id in item_ids:
        targets = list(platforms) if platforms else known_publish_platforms(cfg, item_id)
        for platform in targets:
            if has_snapshot(cfg, item_id, platform):
                continue
            result = _upload_result(cfg, item_id, platform)
            if at:
                result["at"] = at
            chosen = method or infer_method(cfg, item_id, platform, result, default="hand")
            if by:
                chosen = "hand"
            # Already in posted.txt before this call: creative now is not publish-time truth.
            late = item_id in posted(cfg) and read_freeze(cfg, item_id) is None
            row = capture(cfg, item_id, platform, method=chosen, result=result, posted_by=by, at=at,
                          backfilled=late)
            if row:
                written.append(row)
                if at and (result.get("privacy") in (None, "public") or chosen == "hand"):
                    record_public_time(cfg, item_id, platform, at, seq=row["seq"])
    return written


def backfill(cfg, *, dry_run=False):
    """One-time snapshots for already-posted items. Marked backfilled=1."""
    ids = sorted(posted(cfg))
    planned, written = [], []
    for item_id in ids:
        platforms = known_publish_platforms(cfg, item_id)
        for platform in platforms:
            if has_snapshot(cfg, item_id, platform):
                continue
            planned.append((item_id, platform))
            if dry_run:
                continue
            result = _upload_result(cfg, item_id, platform)
            method = infer_method(cfg, item_id, platform, result, default="hand")
            row = capture(cfg, item_id, platform, method=method, result=result, backfilled=True)
            if row:
                written.append(row)
    return {"planned": planned, "written": written, "dry_run": dry_run}


def export_csv(cfg, path):
    path = Path(path)
    rows = list_snapshots(cfg)
    path.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = list(SNAPSHOT_COLUMNS) + ["public_at", "public_recorded_at"]
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: row.get(k) for k in fieldnames})
    return len(rows)
