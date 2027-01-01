"""YouTube titles for GTA clips: the rules in docs/guides/TITLES.md, and checks on what an agent wrote.

A meme keeps its title in `youtube_title:` and the pattern it follows in `title_pattern:`. The line travels to
the upload in output/review/<id>.txt. Without one, YouTube gets the post caption as before."""
import re
from difflib import SequenceMatcher
from pathlib import Path

from storypipe.clean import human

GUIDES = Path(__file__).resolve().parents[1] / "docs/guides"
PATTERNS = ("hidden-detail", "character-moment", "curiosity-warning")
MAX_EMOJIS = 3
_PICTURE = "[\U0001F000-\U0001F1E5\U0001F200-\U0001F3FA\U0001F400-\U0001FAFF\u203C\u2049\u2190-\u21FF\u2300-\u23FF\u2600-\u27BF\u2B00-\u2BFF]"
_TINT = "[\uFE0F\U0001F3FB-\U0001F3FF]*"
# What a viewer sees as one emoji: a flag, a keycap, or a picture with its skin tone and joined parts.
_EMOJI = re.compile(f"[\U0001F1E6-\U0001F1FF]{{2}}|[0-9#*]\uFE0F?\u20E3|{_PICTURE}{_TINT}(?:\u200D{_PICTURE}{_TINT})*")
LIMIT = 91  # YouTube allows 100 characters and the upload adds " #Shorts"


def guide():
    """The title menu for a prompt, without the note on where it came from."""
    return (GUIDES / "TITLES.md").read_text().partition("\n## Where this comes from")[0].strip()


def caption_guide():
    """The caption menu for a prompt, without the measured links."""
    return (GUIDES / "CAPTIONS.md").read_text().partition("\n## From winners")[0].strip()


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("’", ""))


def emojis(text):
    return _EMOJI.findall(text)


def copies_example(text):
    """True when a line is one of the guide's example titles, or one with a word or so changed."""
    line = words(text)
    return any(SequenceMatcher(None, line, words(example), autojunk=False).ratio() >= 0.8
               for example in re.findall(r"^- \[(.+?)\]\(http", guide(), re.M))


def problem(title, pattern=""):
    """Why a title can't be uploaded, or None. Also applies to titles typed by hand."""
    title = human(title)  # as uploaded: an unspaced dash becomes a comma and a space
    size = len(title.encode("utf-16-le")) // 2  # most emojis count as two, as in Storydesk's title box
    if size > LIMIT:
        return f"youtube_title is {size} characters, keep it to {LIMIT}"
    if "<" in title or ">" in title:
        return "youtube_title can't contain < or >"
    if pattern and pattern not in PATTERNS:
        return f"title_pattern must be one of {', '.join(PATTERNS)}"
    return None


def check(title, pattern, caption):
    """Raise ValueError unless an agent's title follows the guide."""
    if not isinstance(title, str) or not title.strip() or title != title.strip() or len(title.splitlines()) != 1:
        raise ValueError("youtube_title needs one line of text")
    if not isinstance(pattern, str) or not pattern:
        raise ValueError(f"title_pattern must be one of {', '.join(PATTERNS)}")
    if error := problem(title, pattern):
        raise ValueError(error)
    if not 1 <= len(emojis(title)) <= MAX_EMOJIS:
        raise ValueError(f"youtube_title has {len(emojis(title))} emojis, use 1 to {MAX_EMOJIS}")
    if "#" in title:
        raise ValueError("leave hashtags out of youtube_title")
    if words(title) == words(caption):
        raise ValueError("youtube_title repeats the caption")
    if copies_example(title):
        raise ValueError(f"{title!r} is an example from TITLES.md, write a new title")
