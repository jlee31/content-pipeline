from storypipe.winners import rank_posts


def test_small_account_breakout_outranks_large_account_modest_multiple():
    """A post many times its own account's median outranks a much larger post
    that is only a small multiple of that large account's median. Hidden or
    zero likes and views never enter the ranking."""
    posts = [
        {"account": "small", "id": "s1", "views": 80, "likes": 8},
        {"account": "small", "id": "s2", "views": 100, "likes": 10},
        {"account": "small", "id": "s3", "views": 120, "likes": 12},
        {"account": "small", "id": "s-win", "views": 5000, "likes": 400},
        {"account": "big", "id": "b1", "views": 900_000, "likes": 9_000},
        {"account": "big", "id": "b2", "views": 1_000_000, "likes": 10_000},
        {"account": "big", "id": "b3", "views": 1_100_000, "likes": 11_000},
        {"account": "big", "id": "b-top", "views": 1_500_000, "likes": 12_000},
        {"account": "small", "id": "hidden-views", "views": None, "likes": 50},
        {"account": "big", "id": "zero-views", "views": 0, "likes": 20},
        {"account": "small", "id": "hidden-likes", "views": 9000, "likes": None},
        {"account": "big", "id": "zero-likes", "views": 2_000_000, "likes": 0},
    ]

    ranked = rank_posts(posts)
    ids = [post["id"] for post in ranked]

    assert ids[0] == "s-win"
    assert ranked[0]["breakout"] > next(post["breakout"] for post in ranked if post["id"] == "b-top")
    assert "hidden-views" not in ids
    assert "zero-views" not in ids
    assert "hidden-likes" not in ids
    assert "zero-likes" not in ids
