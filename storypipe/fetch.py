"""`fetch`: pull top self-posts from the subreddits in config.yaml, score them for video potential, and
write the best into content/reddit/stories/<MMDD>-<NN>.md (title on line 1, post below). work/seen.json remembers picks."""
import html
import math
import re
from datetime import datetime

import requests

from storypipe.config import read_json, write_json
from storypipe.ingest import USER_AGENT, oauth_token

DEFAULTS = {
    "subreddits": ["AITAH", "AmItheAsshole", "tifu", "TrueOffMyChest", "pettyrevenge", "MaliciousCompliance"],
    "time": "day",
    "per_subreddit": 50,
    "min_words": 150,
    "max_words": 2500,
    "picks": 5,
}

# Words that signal a conflict with stakes: the stories that retain.
CONFLICT = (
    "refused", "kicked", "cheated", "lied", "screamed", "blocked", "divorce", "wedding", "inheritance",
    "money", "rent", "police", "fired", "pregnant", "mother in law", "husband", "wife", "boyfriend",
    "girlfriend", "sister", "brother", "my ex", "ultimatum", "secret", "caught", "furious",
)


def settings(cfg):
    return {**DEFAULTS, **(cfg.get("fetch") or {})}


def listing(sub, t, limit):
    """Top posts of r/<sub> for period t (day/week/...), via OAuth when .env has credentials."""
    token = oauth_token()
    headers = {"User-Agent": USER_AGENT}
    if token:
        url, headers["Authorization"] = f"https://oauth.reddit.com/r/{sub}/top", f"bearer {token}"
    else:
        url = f"https://www.reddit.com/r/{sub}/top.json"
    resp = requests.get(url, params={"t": t, "limit": limit, "raw_json": 1}, headers=headers, timeout=20)
    if resp.status_code != 200:
        raise SystemExit(f"r/{sub}: Reddit returned {resp.status_code}. Add REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET "
                         "to .env if this keeps happening.")
    return [c["data"] for c in resp.json()["data"]["children"]]


def usable(post, fc):
    text = post.get("selftext") or ""
    if post.get("over_18") or post.get("stickied") or text.strip() in ("", "[removed]", "[deleted]"):
        return False
    return fc["min_words"] <= len(text.split()) <= fc["max_words"]


def score(post):
    """Rough video potential: engagement, controversy, conflict words, concrete numbers, first person, length."""
    text, title = post.get("selftext") or "", post.get("title") or ""
    low = f"{title} {text}".lower()
    n = len(text.split())
    s = 2 * math.log10((post.get("score") or 0) + 10)
    s += min((post.get("num_comments") or 0) / max(post.get("score") or 1, 1), 1) * 2
    s += min(sum(k in low for k in CONFLICT), 8) * 0.35
    s += 1 if re.search(r"\$\d|\b\d+k\b|\b\d{3,}\b", low) else 0
    s += 1 if re.match(r"\s*(i\b|my\b|so i\b|aita|wibta|aitah)", low) else 0
    s += 1 if 300 <= n <= 1200 else 0
    return round(s, 2)


def score_for(cfg, stem):
    """The recorded score for a story written by `fetch` (work/seen.json), or None if it has no entry
    (e.g. added via `add`/`--text` rather than `fetch`)."""
    seen_file = cfg["work_dir"] / "seen.json"
    if not seen_file.exists():
        return None
    seen = read_json(seen_file)
    for entry in seen.values():
        if entry.get("file") == f"{stem}.md":
            return entry.get("score")
    return None


def run(cfg, n=None):
    fc = settings(cfg)
    n = int(n) if n else fc["picks"]
    seen_file = cfg["work_dir"] / "seen.json"
    seen = read_json(seen_file) if seen_file.exists() else {}

    posts = []
    for sub in fc["subreddits"]:
        try:
            posts += listing(sub, fc["time"], fc["per_subreddit"])
        except SystemExit as e:
            print(e)
    cands = sorted((p for p in posts if p["id"] not in seen and usable(p, fc)), key=score, reverse=True)

    prefix = datetime.now().strftime("%m%d")
    # next free number after the highest one used today (a count would reuse a number after a delete and
    # overwrite that day's later story)
    used = [int(m.group(1)) for f in cfg["stories_dir"].glob(f"{prefix}-*.md")
            if (m := re.fullmatch(rf"{prefix}-(\d+)", f.stem))]
    k = max(used, default=0)
    cfg["stories_dir"].mkdir(parents=True, exist_ok=True)
    written = []
    for p in cands[:n]:
        k += 1
        path = cfg["stories_dir"] / f"{prefix}-{k:02d}.md"
        path.write_text(f"{html.unescape(p['title']).strip()}\n{html.unescape(p['selftext']).strip()}\n")
        seen[p["id"]] = {"file": path.name, "subreddit": p["subreddit"], "score": score(p),
                         "url": "https://www.reddit.com" + p["permalink"]}
        written.append(path)
        print(f"  {path.name}  {score(p):5.2f}  r/{p['subreddit']:<18} {len(p['selftext'].split()):5d}w  {p['title'][:60]}")
    cfg["work_dir"].mkdir(exist_ok=True)
    write_json(seen_file, seen)
    print(f"fetch: {len(written)} new stories from {len(cands)} candidates ({len(posts)} posts)")
    return written
