"""GTA-clips trending feedback (issue #3, scoped to GTA memes only):

- `youtube_trending`: a niche-scoped YouTube search (reusing publish.py's OAuth client) surfaces
  currently-trending hashtags from the highest-viewed recent Shorts in the GTA-clips niche. Cached
  ~daily so a render doesn't hit the API every time; a failed call falls back to the last cache, or [].
- Hashtags merge into meme captions via `merge_tags`, up to `cap` extra on top of the static ones.
- `assets/trending/manual.md` is a hand-edited file for TikTok sounds/hashtag ideas/clip ideas: TikTok's own
  trending data needs its separate, business-verified Research API, not available to this app, so a
  human supplies it instead. `remind_if_stale` nudges you to refresh it about once a week.
"""
import re
import time
from collections import Counter
from datetime import datetime, timedelta, timezone

from storypipe.config import ROOT, read_json, write_json

CACHE_TTL = 24 * 3600          # re-fetch at most once a day
MANUAL_STALE = 7 * 24 * 3600   # nudge about once a week
MANUAL_PATH = ROOT / "assets" / "trending" / "manual.md"

NICHE_QUERIES = {
    "gta": "gta 6 funny moments shorts",
}


def _cache_path(cfg, niche):
    return cfg["work_dir"] / "trending" / f"{niche}.json"


def youtube_trending(cfg, niche, client=None):
    """Top hashtags from this niche's highest-viewed recent Shorts, cached ~daily. Never raises: a
    failed API call falls back to the last cache (even if stale), or [] if there's no cache either."""
    path = _cache_path(cfg, niche)
    cached = read_json(path) if path.exists() else None
    if cached and time.time() - cached.get("fetched", 0) < CACHE_TTL:
        return cached["hashtags"]
    try:
        if client is None:
            from storypipe.publish import ACCOUNTS, youtube_client
            # the niche's own channel; never pop a browser login in the middle of a render
            client = youtube_client(cfg, niche if niche in ACCOUNTS else "stories", interactive=False)
        since = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%dT%H:%M:%SZ")
        resp = client.search().list(part="snippet", type="video", order="viewCount",
                                     q=NICHE_QUERIES[niche], videoDuration="short",
                                     publishedAfter=since, maxResults=25).execute()
    except (Exception, SystemExit) as e:  # youtube_client raises SystemExit for a missing secret / login
        print(f"trending: couldn't fetch {niche} trends ({e}); using cached/static tags only")
        return cached["hashtags"] if cached else []
    counts = Counter()
    for item in resp.get("items", []):
        text = f"{item['snippet']['title']} {item['snippet']['description']}".lower()
        counts.update(re.findall(r"#\w+", text))
    top = [h for h, _ in counts.most_common(15)]
    path.parent.mkdir(parents=True, exist_ok=True)
    write_json(path, {"fetched": time.time(), "hashtags": top})
    return top


def merge_tags(static, extra, cap=8):
    """`static` tags are always kept as-is; up to `cap` additional trending tags are appended on top,
    deduped case-insensitively against the static ones (and each other)."""
    seen = {h.lower() for h in static.split() if h.startswith("#")}
    added = []
    for h in extra:
        if len(added) >= cap:
            break
        if h.lower() not in seen:
            seen.add(h.lower())
            added.append(h)
    return f"{static} {' '.join(added)}".strip() if added else static


def manual_context():
    """trending/manual.md's contents, or None if it doesn't exist."""
    return MANUAL_PATH.read_text().strip() if MANUAL_PATH.exists() else None


def manual_is_stale():
    """True if assets/trending/manual.md is missing, or hasn't been touched in over a week."""
    if not MANUAL_PATH.exists():
        return True
    return time.time() - MANUAL_PATH.stat().st_mtime > MANUAL_STALE


def remind_if_stale():
    if manual_is_stale():
        print("trending: assets/trending/manual.md is missing or over a week old. Add any TikTok sounds, "
              "hashtags, or clip ideas you've noticed so automemes can use them.")
