from storypipe.winners import channel_is_gta_account, classify_line, patterns_for, rank_posts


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


def test_titles_map_onto_more_than_one_format():
    assert classify_line("What Happens If You Crouch in a Pool in GTA 6?") == "what-if"
    assert classify_line("They Kept This 18 Year Old Meme ALIVE in GTA 6") == "reference-hook"
    assert classify_line("Gangnam style Trend / VICE CITY / GTA 6") == "reference-hook"
    assert classify_line("Let Him Cook Jason Statham GTA 6") == "reference-hook"
    assert classify_line("Jason Is Merciless GTA 6") == "event-hook"
    assert classify_line("His Dad is in GTA VI") is None
    assert classify_line("When GTA 6 Is More Important Than Your Wife") == "relatable-setup"
    assert classify_line("Cuando Vas al TACÓN de GTA 6") == "relatable-setup"
    assert classify_line("一起来跳舞吧 gta 6") == "reference-hook"


def test_a_meme_page_with_five_gta_shorts_counts():
    posts = [{"title": "GTA 6 clip"}] * 5 + [{"title": "other game"}] * 25
    assert channel_is_gta_account(posts)
    assert not channel_is_gta_account([{"title": "GTA 6 clip"}] * 4)


def test_a_viral_post_is_kept_when_a_smaller_account_breaks_out_harder():
    ranked = [
        {
            "account": "small", "account_name": "Small", "id": "what-if",
            "views": 2_000_000, "likes": 1000, "breakout": 40, "median_views": 50_000,
            "low_confidence": False, "title": "What Happens If You Crouch in a Pool in GTA 6",
            "url": "https://www.youtube.com/shorts/what",
        },
        {
            "account": "big", "account_name": "Big", "id": "dance",
            "views": 9_000_000, "likes": 1000, "breakout": 8, "median_views": 1_000_000,
            "low_confidence": False, "title": "Gangnam style Trend in GTA 6",
            "url": "https://www.youtube.com/shorts/dance",
        },
        {
            "account": "big", "account_name": "Big", "id": "what-if-views",
            "views": 12_000_000, "likes": 1000, "breakout": 6, "median_views": 2_000_000,
            "low_confidence": False, "title": "What Happens If You Eat TOO MUCH in GTA 6",
            "url": "https://www.youtube.com/shorts/eat",
        },
    ]
    formats = {block["format"]: block for block in patterns_for(ranked)}
    assert set(formats) == {"what-if", "reference-hook"}
    assert "Small" in formats["what-if"]["evidence"]
    assert "12000000" in formats["what-if"]["also"]
    assert "9000000" in formats["reference-hook"]["evidence"]
