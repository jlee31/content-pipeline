"""Stage 1: turn a Reddit URL or a text file into work/<id>/story.json."""
import html
import os
import re
from datetime import datetime, timezone
from pathlib import Path

import requests

from storypipe.config import write_json

USER_AGENT = "storypipe/0.1 (personal story-video tool)"


def slugify(text, n=40):
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:n].rstrip("-")


def post_id(url):
    m = re.search(r"/comments/([a-z0-9]+)", url) or re.search(r"redd\.it/([a-z0-9]+)", url)
    if not m:
        raise SystemExit(f"can't find a post id in {url}")
    return m[1]


def oauth_token():
    """App-only OAuth token from REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET in .env, or None."""
    cid, secret = os.getenv("REDDIT_CLIENT_ID"), os.getenv("REDDIT_CLIENT_SECRET")
    if not (cid and secret):
        return None
    resp = requests.post(
        "https://www.reddit.com/api/v1/access_token",
        auth=(cid, secret), data={"grant_type": "client_credentials"},
        headers={"User-Agent": USER_AGENT}, timeout=20,
    )
    resp.raise_for_status()
    return resp.json()["access_token"]


def fetch_post(url):
    pid = post_id(url)
    token = oauth_token()
    if token:
        resp = requests.get(f"https://oauth.reddit.com/comments/{pid}", params={"limit": 1},
                            headers={"User-Agent": USER_AGENT, "Authorization": f"bearer {token}"}, timeout=20)
    else:
        resp = requests.get(f"https://www.reddit.com/comments/{pid}.json",
                            headers={"User-Agent": USER_AGENT}, timeout=20)
    if resp.status_code != 200:
        raise SystemExit(
            f"Reddit returned {resp.status_code} for {url}.\n"
            "Either add REDDIT_CLIENT_ID / REDDIT_CLIENT_SECRET to .env (see README), or copy the post "
            "into a text file (title on the first line) and run with --text."
        )
    return resp.json()[0]["data"]["children"][0]["data"]


def from_url(url):
    return from_post(fetch_post(url))


def from_post(post):
    return {
        "id": post["id"],
        "source": "reddit",
        "url": "https://www.reddit.com" + post["permalink"],
        "subreddit": post["subreddit"],
        "author": post["author"],
        "score": post["score"],
        "flair": post.get("link_flair_text"),
        "title": html.unescape(post["title"]),
        "body": html.unescape(post["selftext"]).replace("\u200b", ""),
    }


TITLE_SUBREDDITS = {"AITA": "AmItheAsshole", "AITAH": "AITAH", "WIBTA": "AmItheAsshole", "TIFU": "tifu"}


def guess_subreddit(title):
    first = re.split(r"\W", title.strip(), maxsplit=1)[0].upper()
    return TITLE_SUBREDDITS.get(first, "AskReddit")


HEADER_KEYS = {"title", "hook", "part", "subreddit", "source", "voice", "bg", "speed", "length", "id", "tts"}


def parse_header(text):
    """Script files start with `key: value` lines and a `---` separator. Plain story files don't."""
    head, sep, body = text.partition("\n---\n")
    fields = {}
    for line in head.splitlines() if sep else []:
        key, _, value = line.partition(":")
        if key.strip().lower() in HEADER_KEYS:
            fields[key.strip().lower()] = value.strip()
    if not sep or "title" not in fields:
        return {}, text
    return fields, body


def from_text(path):
    text = Path(path).read_text().strip()
    fields, body = parse_header(text)
    if fields:
        title = fields["title"]
    else:
        title, _, body = text.partition("\n")
        title = title.lstrip("# ").strip()
    part = fields.get("part")
    return {
        "id": fields.get("id") or slugify(title) + (f"-p{part.split('/')[0].strip()}" if part else ""),
        "source": "text",
        "url": None,
        "subreddit": fields.get("subreddit") or guess_subreddit(title),
        "author": None,
        "score": None,
        "flair": None,
        "title": title,
        "hook": fields.get("hook"),
        "part": part,
        "original": fields.get("source"),
        "voice": fields.get("voice"),
        "bg": fields.get("bg"),
        "tts": fields.get("tts"),
        "speed": float(fields["speed"]) if fields.get("speed") else None,
        "length": [float(x) for x in fields["length"].split("-")] if fields.get("length") else None,
        "body": body.strip(),
    }


def run(cfg, url=None, text=None):
    story = from_url(url) if url else from_text(text)
    story["added_at"] = datetime.now(timezone.utc).isoformat()
    d = cfg["work_dir"] / story["id"]
    d.mkdir(parents=True, exist_ok=True)
    write_json(d / "story.json", story)
    print(f"added {story['id']}: {story['title']}")
    return story["id"]
