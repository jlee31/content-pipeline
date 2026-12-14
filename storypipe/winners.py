"""Rank recent posts by how far they break from their own account's median.

A small account's outlier can outrank a large account's biggest post when the
large post is only a small multiple of that account's usual views. Posts with
hidden or zero likes or views are left out: there is no count to rank on.
"""
import statistics


def _positive(value):
    """A usable public count. Hidden (None or non-numeric) and zero are not."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if value <= 0:
        return None
    return value


def rank_posts(posts, *, cap=3, min_posts=5):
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
