"""Stage 5b: story.json -> card.png, a Reddit-style post card shown while the title is read."""
import random

from PIL import Image, ImageDraw, ImageFont

from storypipe.clean import human
from storypipe.config import read_json
from storypipe.fonts import resolve

FONT_BOLD = resolve("/System/Library/Fonts/Supplemental/Arial Bold.ttf")
FONT = resolve("/System/Library/Fonts/Supplemental/Arial.ttf")
CARD_W, PAD = 940, 44
ORANGE, GREY, BLACK = (255, 69, 0), (120, 124, 126), (26, 26, 27)


def short_count(n):
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def wrap(draw, text, font, max_w):
    lines, line = [], ""
    for word in text.split():
        trial = f"{line} {word}".strip()
        if draw.textlength(trial, font=font) <= max_w:
            line = trial
        else:
            lines.append(line)
            line = word
    lines.append(line)
    return lines


def render_card(story, seed=None):
    rng = random.Random(seed or story["id"])
    subreddit = story["subreddit"] or "AskReddit"
    author = story["author"] or f"throwaway_{rng.randint(1000, 9999)}"
    score = story["score"] or rng.randint(8000, 45000)
    comments = max(1, score // rng.randint(8, 15))

    f_title = ImageFont.truetype(FONT_BOLD, 50)
    f_name = ImageFont.truetype(FONT_BOLD, 32)
    f_meta = ImageFont.truetype(FONT, 30)
    scratch = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    title = human(story.get("hook") or story["title"])  # the card shows what is being read
    if story.get("part"):
        title += f" (Part {story['part']})"
    title_lines = wrap(scratch, title, f_title, CARD_W - 2 * PAD)
    line_h = 62
    height = PAD + 90 + 24 + line_h * len(title_lines) + 30 + 50 + PAD

    img = Image.new("RGBA", (CARD_W, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle((0, 0, CARD_W - 1, height - 1), radius=36, fill="white")

    # header: avatar, subreddit, user
    draw.ellipse((PAD, PAD, PAD + 90, PAD + 90), fill=ORANGE)
    draw.text((PAD + 45, PAD + 45), "r/", font=ImageFont.truetype(FONT_BOLD, 40), fill="white", anchor="mm")
    draw.text((PAD + 112, PAD + 10), f"r/{subreddit}", font=f_name, fill=BLACK)
    draw.text((PAD + 112, PAD + 52), f"u/{author}", font=f_meta, fill=GREY)

    y = PAD + 90 + 24
    for line in title_lines:
        draw.text((PAD, y), line, font=f_title, fill=BLACK)
        y += line_h
    y += 30

    # footer: upvote arrow + score, comment bubble + count
    x = PAD
    draw.polygon([(x, y + 30), (x + 18, y + 6), (x + 36, y + 30)], fill=ORANGE)
    draw.rectangle((x + 11, y + 30, x + 25, y + 44), fill=ORANGE)
    draw.text((x + 50, y + 8), short_count(score), font=f_name, fill=BLACK)
    x += 50 + draw.textlength(short_count(score), font=f_name) + 50
    draw.rounded_rectangle((x, y + 6, x + 40, y + 36), radius=10, outline=GREY, width=4)
    draw.polygon([(x + 8, y + 34), (x + 8, y + 46), (x + 20, y + 34)], fill=GREY)
    draw.text((x + 54, y + 8), short_count(comments), font=f_name, fill=BLACK)
    return img


def run(cfg, d):
    render_card(read_json(d / "story.json")).save(d / "card.png")
    print("card: card.png")
