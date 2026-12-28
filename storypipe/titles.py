"""YouTube titles for GTA clips: the rules in docs/guides/TITLES.md, and checks on what an agent wrote.

A meme keeps its title in `youtube_title:` and the pattern it follows in `title_pattern:`. The line travels to
the upload in output/review/<id>.txt. Without one, YouTube gets the post caption as before."""
import re
from difflib import SequenceMatcher
from pathlib import Path

GUIDES = Path(__file__).resolve().parents[1] / "docs/guides"
PATTERNS = ("hidden-detail", "character-moment", "curiosity-warning")
LIMIT = 91  # YouTube allows 100 characters and the upload adds " #Shorts"


def guide():
    """The title menu for a prompt, without the note on where it came from."""
    return (GUIDES / "TITLES.md").read_text().partition("\n## Where this comes from")[0].strip()


def caption_guide():
    """The caption menu for a prompt, without the measured links."""
    return (GUIDES / "CAPTIONS.md").read_text().partition("\n## From winners")[0].strip()


def words(text):
    return re.findall(r"[a-z0-9]+", text.lower().replace("'", "").replace("’", ""))


def copies_example(text):
    """True when a line is one of the guide's example titles, or one with a word or so changed."""
    line = words(text)
    return any(SequenceMatcher(None, line, words(example), autojunk=False).ratio() >= 0.8
               for example in re.findall(r"^- \[(.+?)\]\(http", guide(), re.M))


def problem(title, pattern=""):
    """Why a title can't be uploaded, or None. Also applies to titles typed by hand."""
    if len(title) > LIMIT:
        return f"youtube_title is {len(title)} characters, keep it to {LIMIT}"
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
    if "#" in title:
        raise ValueError("leave hashtags out of youtube_title")
    if words(title) == words(caption):
        raise ValueError("youtube_title repeats the caption")
    if copies_example(title):
        raise ValueError(f"{title!r} is an example from TITLES.md, write a new title")
