"""Hand-written clip ideas for GTA memes.

`trending/manual.md` is where you jot TikTok sounds, hashtags, and clip ideas. `automemes` reads it
and uses it when picking and captioning moments. `remind_if_stale` nudges you about once a week.
"""
import time

from storypipe.config import ROOT

MANUAL_STALE = 7 * 24 * 3600   # nudge about once a week
MANUAL_PATH = ROOT / "trending" / "manual.md"


def manual_context():
    """trending/manual.md's contents, or None if it doesn't exist."""
    return MANUAL_PATH.read_text().strip() if MANUAL_PATH.exists() else None


def manual_is_stale():
    """True if trending/manual.md is missing, or hasn't been touched in over a week."""
    if not MANUAL_PATH.exists():
        return True
    return time.time() - MANUAL_PATH.stat().st_mtime > MANUAL_STALE


def remind_if_stale():
    if manual_is_stale():
        print("trending: trending/manual.md is missing or over a week old. Add any TikTok sounds, "
              "hashtags, or clip ideas you've noticed so automemes can use them.")
