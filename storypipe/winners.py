"""Find GTA-clip posts that break out from their own account, and write a brief.

The input is accounts, not a hand-picked list of winners. Each account's recent
Shorts are scored as views divided by that account's median views. A small
account's outlier can outrank a large account's biggest post when the large
post is only a small multiple of its usual views.

Posts with hidden or zero likes or views are left out: there is no count to
rank on. TikTok and Instagram are recorded as sources this repo cannot measure.
"""
import html
import re
import statistics
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from storypipe.config import ROOT

ACCOUNTS_PATH = ROOT / "assets" / "trending" / "accounts.md"
BRIEFS_DIR = ROOT / "assets" / "trending" / "briefs"
ZONE = ZoneInfo("America/Toronto")

SEARCH_QUERIES = (
    "gta 6 funny moments shorts",
    "gta 6 clips shorts",
    "gta 6 shorts",
    "gta vi shorts",
    "gta 6 meme shorts",
)
SEARCH_DAYS = 30
MAX_CANDIDATES = 40
PER_QUERY = 10
UPLOADS = 30
SHORT_SECONDS = 60
PER_ACCOUNT = 3
MIN_POSTS = 5
BREAKOUT_MIN = 2.0

# Moves describe the shape to reuse. They are not anyone's caption, sound, or edit.
MOVES = {
    "event-hook": "Give a short judgment of the person on screen. Do not narrate the action.",
    "short-reaction": "Put a few reaction words on a fail the viewer can already see.",
    "reaction-face": "Show a face reacting to the payoff instead of explaining the clip.",
    "loose-chaos": "Let the crash, ragdoll, or cop pileup play without a setup line.",
    "relatable-setup": "Use a me-when or POV line only when a stranger can match it to the picture.",
    "ranking-compilation": "A ranking title packages many clips. It is not a caption for one gameplay clip, so leave the single-clip menu alone.",
    "what-if": "Ask what happens if you try one specific thing, then show the result.",
    "reference-hook": "Point at one old meme or detail the viewer already knows, then show it in the game.",
}
# prefer: a single-clip format that actually broke out. keep: do not add a shape that is not a single-clip caption.
MENU = {
    "event-hook": "prefer",
    "short-reaction": "prefer",
    "reaction-face": "prefer",
    "loose-chaos": "prefer",
    "relatable-setup": "prefer",
    "ranking-compilation": "keep",
    "what-if": "add",
    "reference-hook": "add",
}


def _positive(value):
    """A usable public count. Hidden (None or non-numeric) and zero are not."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0:
        return None
    return value


def rank_posts(posts, *, cap=PER_ACCOUNT, min_posts=MIN_POSTS):
    """Score each usable post as views / that account's median views.

    At most `cap` posts from one account are returned. An account with fewer
    than `min_posts` usable posts is flagged `low_confidence` and still ranked.
    """
    by_account = {}
    for post in posts:
        views = _positive(post.get("views"))
        likes = _positive(post.get("likes"))
        if views is None or likes is None:
            continue
        by_account.setdefault(post["account"], []).append((post, views))

    scored = []
    for items in by_account.values():
        median = statistics.median(views for _, views in items)
        low_confidence = len(items) < min_posts
        items.sort(key=lambda item: item[1] / median, reverse=True)
        for post, views in items[:cap]:
            row = dict(post)
            row["breakout"] = views / median
            row["median_views"] = median
            row["low_confidence"] = low_confidence
            row["sample_size"] = len(items)
            scored.append(row)
    scored.sort(key=lambda row: (-row["breakout"], -row["views"], str(row.get("id", ""))))
    return scored


def _seconds(value):
    match = re.fullmatch(r"P(?:(\d+)D)?T?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?", value or "")
    if match and any(match.groups()):
        return sum(float(part or 0) * scale for part, scale in zip(match.groups(), (86400, 3600, 60, 1)))
    return None


def _count(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _gta_clip(title):
    text = html.unescape(title or "").lower()
    if "tutorial" in text or "how to" in text or "capcut" in text:
        return False
    return "gta" in text or "grand theft" in text


def channel_is_gta_account(posts):
    """A channel that actually posts GTA clips, not one viral mention.

    At least 5 recent Shorts have to mention GTA. A bigger meme page that also
    posts other games still counts. Ranking later uses only the GTA titles, so
    one unrelated hit does not set the median.
    """
    if not posts:
        return False
    gta = sum(1 for post in posts if _gta_clip(post.get("title")))
    return gta >= MIN_POSTS


def known_channels(text):
    found = []
    for line in text.splitlines():
        if line.startswith("- channel:"):
            channel_id = line.split(":", 1)[1].strip()
            if channel_id:
                found.append(channel_id)
    return found


def _channel_blocks(text):
    """Name and url already written for each channel id."""
    blocks = {}
    current = None
    for line in text.splitlines():
        if line.startswith("- channel:"):
            current = line.split(":", 1)[1].strip()
            blocks[current] = {"channel": current}
            continue
        if current and line.startswith("  ") and ":" in line:
            key, _, value = line.strip().partition(":")
            blocks[current][key.strip()] = value.strip()
            continue
        if line.startswith("- ") or line.startswith("## "):
            current = None
    return blocks


def append_channels(channels, path=ACCOUNTS_PATH):
    """Add channels the search justified. Existing ids are left as they are."""
    text = path.read_text() if path.exists() else "# GTA clip accounts\n\n## channels\n"
    have = set(known_channels(text))
    fresh = [channel for channel in channels if channel["id"] not in have]
    if not fresh:
        return []
    if "## channels" not in text:
        text = text.rstrip() + "\n\n## channels\n"
    lines = [text.rstrip(), ""]
    for channel in fresh:
        lines.append(f"- channel: {channel['id']}")
        lines.append(f"  name: {channel['name']}")
        lines.append(f"  url: {channel['url']}")
        lines.append(f"  source: {channel['source']}")
        if channel.get("sample"):
            lines.append(f"  sample: {channel['sample']}")
    path.write_text("\n".join(lines).rstrip() + "\n")
    return fresh


def readable_line(post):
    """First line we can actually read. A hashtag-only title falls through to the description."""
    title = (post.get("title") or "").strip()
    if title and not title.lstrip().startswith("#"):
        return title.splitlines()[0].strip()
    for line in (post.get("description") or "").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            return line
    return title.splitlines()[0].strip() if title else ""


def classify_line(line):
    """Map a readable line onto a caption format. A generic GTA title is not a format."""
    raw = " ".join(html.unescape(line or "").lower().split())
    core = " ".join(word for word in raw.split() if not word.startswith("#")).strip(" ?!.,")
    if not core:
        return None
    if core.startswith("how to") or "glitch" in core:
        return None
    if core.startswith("ranking"):
        return "ranking-compilation"
    if core.startswith(("what happens if", "what if")):
        return "what-if"
    if core.startswith(("do ", "can ", "will ")) and (" in gta" in core or core.endswith(("gta 6", "gta vi"))):
        return "what-if"
    if core.startswith((
        "me when", "pov:", "pov ", "when ", "cuando ", "quando ", "nobody:", "nobody ",
    )):
        return "relatable-setup"
    if core.startswith("my ") and any(piece in core for piece in (" when ", " after ")):
        return "relatable-setup"
    if "reaction" in core or "looking at" in core or "staring" in core:
        return "reaction-face"
    if any(piece in core for piece in (
        "meme", "is actually back", "finally fixed", "they kept", "trend",
        "gangnam", "let him cook", "terminator", "dance", "跳舞",
    )):
        return "reference-hook"
    if len(core.split()) <= 6 and any(piece in core for piece in ("nah", "bro", "bruh", "nope", "ain't", "aint", "oh no")):
        return "short-reaction"
    if any(piece in core for piece in ("ragdoll", "crash", "explod", "chaos")):
        return "loose-chaos"
    if any(name in core for name in ("jason", "lucia", "mandy")) and "gta" in core:
        return "event-hook"
    return None


def _snip(exc):
    return " ".join(str(exc).split())[:240]


def discover_channels(client, have, failures):
    """Channels from a short YouTube search whose hit title is a GTA clip."""
    since = (datetime.now(timezone.utc) - timedelta(days=SEARCH_DAYS)).strftime("%Y-%m-%dT%H:%M:%SZ")
    found = []
    seen = set(have)
    for query in SEARCH_QUERIES:
        added = 0
        try:
            resp = client.search().list(
                part="snippet", type="video", order="viewCount", q=query,
                videoDuration="short", publishedAfter=since, maxResults=25,
            ).execute()
        except (Exception, SystemExit) as exc:
            failures.append(f"YouTube search {query!r} failed ({_snip(exc)})")
            continue
        for item in resp.get("items", []):
            snippet = item.get("snippet") or {}
            title = snippet.get("title") or ""
            channel_id = snippet.get("channelId")
            if not channel_id or channel_id in seen or not _gta_clip(title):
                continue
            seen.add(channel_id)
            handle = snippet.get("channelTitle") or channel_id
            found.append({
                "id": channel_id,
                "name": handle,
                "url": f"https://www.youtube.com/channel/{channel_id}",
                "source": f'YouTube search {query!r} on {datetime.now(ZONE).strftime("%Y-%m-%d")}',
                "sample": html.unescape(title),
            })
            added += 1
            if added >= PER_QUERY or len(found) >= MAX_CANDIDATES:
                break
    return found


def channel_posts(client, channel, failures):
    """Recent Shorts on one channel, with public view and like counts when YouTube returns them."""
    try:
        listing = client.channels().list(part="contentDetails,snippet", id=channel["id"]).execute()
        items = listing.get("items") or []
        if not items:
            failures.append(f"YouTube channel {channel['name']}: no channel returned")
            return []
        uploads = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
        custom = (items[0].get("snippet") or {}).get("customUrl")
        if custom:
            channel["url"] = "https://www.youtube.com/" + (custom if custom.startswith("@") else f"@{custom}")
            channel["name"] = (items[0].get("snippet") or {}).get("title") or channel["name"]
        playlist = client.playlistItems().list(
            part="contentDetails", playlistId=uploads, maxResults=UPLOADS,
        ).execute()
    except (Exception, SystemExit) as exc:
        failures.append(f"YouTube channel {channel['name']} uploads failed ({_snip(exc)})")
        return []

    ids = [item.get("contentDetails", {}).get("videoId") for item in playlist.get("items") or []]
    ids = [video_id for video_id in ids if video_id]
    if not ids:
        return []
    try:
        videos = client.videos().list(
            part="statistics,contentDetails,snippet", id=",".join(ids),
        ).execute()
    except (Exception, SystemExit) as exc:
        failures.append(f"YouTube videos for {channel['name']} failed ({_snip(exc)})")
        return []

    posts = []
    for video in videos.get("items") or []:
        seconds = _seconds((video.get("contentDetails") or {}).get("duration"))
        if seconds is None or seconds > SHORT_SECONDS:
            continue
        snippet = video.get("snippet") or {}
        stats = video.get("statistics") or {}
        video_id = video["id"]
        posts.append({
            "account": channel["id"],
            "account_name": channel["name"],
            "id": video_id,
            "url": f"https://www.youtube.com/shorts/{video_id}",
            "title": html.unescape(snippet.get("title") or ""),
            "description": html.unescape(snippet.get("description") or ""),
            "views": _count(stats.get("viewCount")),
            "likes": _count(stats.get("likeCount")),
            "published": snippet.get("publishedAt") or "",
        })
    return posts


def pull_youtube(client, failures, path=ACCOUNTS_PATH):
    text = path.read_text() if path.exists() else ""
    saved = _channel_blocks(text)
    channels = []
    for channel_id in known_channels(text):
        block = saved.get(channel_id, {})
        channels.append({
            "id": channel_id,
            "name": block.get("name") or channel_id,
            "url": block.get("url") or f"https://www.youtube.com/channel/{channel_id}",
            "source": block.get("source") or "assets/trending/accounts.md",
            "sample": block.get("sample") or "",
        })
    discovered = discover_channels(client, [channel["id"] for channel in channels], failures)
    posts = []
    used = []
    rejected = []
    saved_ids = {item["id"] for item in channels}
    for channel in channels + discovered:
        batch = channel_posts(client, channel, failures)
        gta = sum(1 for post in batch if _gta_clip(post.get("title")))
        if not channel_is_gta_account(batch):
            rejected.append({
                "name": channel["name"],
                "gta": gta,
                "total": len(batch),
            })
            continue
        posts.extend(post for post in batch if _gta_clip(post.get("title")))
        used.append(channel)
    fresh = [channel for channel in used if channel["id"] not in saved_ids]
    return posts, fresh, used, rejected


def _whole(value):
    return str(int(round(float(value))))


def _evidence(post):
    name = post.get("account_name") or post["account"]
    views = int(post["views"])
    median_text = _whole(post["median_views"])
    flag = " (low-confidence, fewer than 5 usable posts)" if post["low_confidence"] else ""
    return f"{name}, {post['breakout']:.1f}x its median ({views} views vs {median_text}){flag}, {post['url']}"


def patterns_for(ranked):
    """One block per format that a confident post actually shows.

    The block follows the biggest breakout. When a different post in that format
    has more views, it is kept too, so a viral account is not dropped just because
    a smaller account has a higher multiple. Low-confidence ratios are not menu changes.
    """
    best = {}
    most_viewed = {}
    for post in ranked:
        if post["low_confidence"] or post["breakout"] < BREAKOUT_MIN:
            continue
        kind = classify_line(readable_line(post))
        if kind is None:
            continue
        current = best.get(kind)
        if current is None or post["breakout"] > current["breakout"]:
            best[kind] = post
        viewed = most_viewed.get(kind)
        if viewed is None or post["views"] > viewed["views"]:
            most_viewed[kind] = post
    blocks = []
    for kind, post in sorted(best.items(), key=lambda item: -item[1]["breakout"]):
        line = readable_line(post)
        article = "an" if kind[:1] in "aeiou" else "a"
        viewed = most_viewed.get(kind)
        also = None
        if viewed is not None and viewed.get("id") != post.get("id"):
            also = f"{readable_line(viewed)} — {_evidence(viewed)}"
        blocks.append({
            "format": kind,
            "first_line": line,
            "why": (
                f"{post.get('account_name') or post['account']} usually gets about "
                f"{_whole(post['median_views'])} views on a recent short. This one reached "
                f"{int(post['views'])}, {post['breakout']:.1f}x that median. The line we can read "
                f"is {article} {kind} title."
            ),
            "move": MOVES[kind],
            "evidence": _evidence(post),
            "also": also,
            "menu": MENU[kind],
        })
    return blocks


def render_brief(day, ranked, failures, channels, posts, rejected):
    dropped_views = sum(1 for post in posts if _positive(post.get("views")) is None)
    dropped_likes = sum(
        1 for post in posts
        if _positive(post.get("views")) is not None and _positive(post.get("likes")) is None
    )
    lines = [
        f"# GTA clip winner brief — {day}",
        "",
        "Each account's recent YouTube Shorts are scored as views divided by that account's own median views. "
        "At most 3 posts per account make the list. An account with fewer than 5 usable posts is low-confidence. "
        "Hidden or zero likes and views are dropped. The lines are YouTube titles, the text this run could read, "
        "not a transcript of on-screen captions. Nothing here is copied into our clips.",
        "",
        "## Sources",
        "",
        "- TikTok @gta6clip_z (GitHub issue #9): not measured. This repo has no TikTok Research API, "
        "and the public oEmbed for the linked post returned 404.",
        "- Instagram reels linked on issue #9: not measured. No read API is configured, and the public "
        "pages did not return an account name or a view count.",
        "- YouTube videos linked on issue #9: not used as accounts. The titles are a Willem Dafoe reaction clip "
        "(Meme Clips), a CapCut tutorial (BangCut7), and \"She Got Humbled Real Quick\" (OSP SAMA). "
        "None of those titles show a GTA clip account.",
    ]
    if channels:
        names = ", ".join(channel["name"] for channel in channels)
        lines.append(
            f"- YouTube searches {', '.join(repr(query) for query in SEARCH_QUERIES)}, last {SEARCH_DAYS} days, "
            f"highest-viewed Shorts: kept {len(channels)} channel(s) with at least {MIN_POSTS} recent GTA clips: {names}."
        )
    else:
        lines.append(
            "- YouTube search: no channel whose recent Shorts are mostly GTA clips returned a usable post."
        )
    if rejected:
        shown = ", ".join(
            f"{item['name']} ({item['gta']}/{item['total']} GTA titles)" for item in rejected[:12]
        )
        extra = f" and {len(rejected) - 12} more" if len(rejected) > 12 else ""
        lines.append(
            "- Rejected search hits that are not GTA clip accounts "
            f"(need at least {MIN_POSTS} GTA titles among recent Shorts): {shown}{extra}."
        )
    for failure in failures:
        lines.append(f"- Failed: {failure}")
    lines.append(
        f"- Counts: {len(posts)} Shorts read, {dropped_views} dropped for hidden or zero views, "
        f"{dropped_likes} dropped for hidden or zero likes, {len(ranked)} ranked."
    )
    lines += ["", "## Ranked posts", ""]
    if not ranked:
        lines.append("No post had both a public view count and a public like count, so nothing was ranked.")
    else:
        lines.append("| account | breakout | views | median | sample | confidence | first line | url |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for post in ranked:
            name = (post.get("account_name") or post["account"]).replace("|", "/")
            line = readable_line(post).replace("|", "/")
            confidence = "low" if post["low_confidence"] else "ok"
            median = _whole(post["median_views"])
            lines.append(
                f"| {name} | {post['breakout']:.1f}x | {int(post['views'])} | {median} | "
                f"{post['sample_size']} | {confidence} | {line} | {post['url']} |"
            )
    lines += ["", "## Patterns", ""]
    blocks = patterns_for(ranked)
    if not blocks:
        lines += [
            "No confident post both doubled its own account's median and showed a caption format in text we can read. "
            "Generic titles like \"GTA 6 funny moments\" are not a format. Menu stays as it is.",
            "",
            "- format: none",
            "- move: Leave the caption menu unchanged until a readable winner clears its own account's median.",
            "- evidence: no ranked post met that bar",
            "- menu change: keep",
            "",
        ]
    for block in blocks:
        lines += [
            f"### {block['format']}",
            "",
            f"- format: {block['format']}",
            f"- first line: {block['first_line']}",
            f"- why: {block['why']}",
            f"- move: {block['move']}",
            f"- evidence: {block['evidence']}",
            *([f"- also viewed: {block['also']}"] if block.get("also") else []),
            f"- menu change: {block['menu']}",
            "",
        ]
    return "\n".join(lines).rstrip() + "\n"


def brief_path(day):
    return BRIEFS_DIR / f"{day}.md"


def run(cfg, client=None, now=None):
    """Pull what this repo can read, rank it, and write today's brief. Never invents a view count."""
    day = (now or datetime.now(ZONE)).strftime("%Y-%m-%d")
    failures = []
    posts = []
    channels = []
    discovered = []
    rejected = []
    if client is None:
        try:
            from storypipe.publish import youtube_client
            client = youtube_client(cfg, "gta", interactive=False)
        except (Exception, SystemExit) as exc:
            failures.append(f"YouTube login unavailable ({_snip(exc)})")
            client = None
    if client is not None:
        posts, discovered, channels, rejected = pull_youtube(client, failures)
        append_channels(discovered)
    ranked = rank_posts(posts)
    path = brief_path(day)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_brief(day, ranked, failures, channels, posts, rejected))
    snapshot = cfg["work_dir"] / "trending" / f"winners-{day}.json"
    snapshot.parent.mkdir(parents=True, exist_ok=True)
    from storypipe.config import write_json
    write_json(snapshot, {
        "day": day,
        "failures": failures,
        "channels": channels,
        "ranked": ranked,
        "posts": posts,
    })
    return path
