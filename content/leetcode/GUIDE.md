# Narrated LeetCode animations

One folder per problem: `content/leetcode/<slug>/`. Each one is a ~1.5-2.5 minute landscape 1080p explainer in
the ByteQuest style (ManimGL, dark background, colored tiles, Kokoro voice-over). `palindromes/` and
`carfleet/` are finished examples. Read both `scene.py` files before writing a new one.

## Files

```
content/leetcode/<slug>/
  request.md       the user's question + notes (written by `storypipe leet`; don't edit)
  narration.py     LINES = [(key, text), ...]   optional VOICE = "am_michael", SPEED = 1.1
  caption.txt      YouTube/TikTok post text (see "Caption")
  make_images.py   optional: Pillow-drawn PNG props -> images/   (cars, books, coins, flags, check/cross badges)
  scene.py         class <Name>(NarratedScene), exactly one NarratedScene subclass
  audio/ output/   generated
```

Shared code is in `content/leetcode/common/` (don't edit it):
- `narrated.py`: `NarratedScene` (`say`, `sync`, `self.image(name, height=|width=)`), `tile`, `tiles_for`,
  `complexity_card`, colors `PURE_RED PURE_GREEN TRUE_C FALSE_C`.
- `build.sh content/leetcode/<slug>`: TTS (only changed lines are re-voiced) → `make_images.py` → render.
  Prints `[timing] '<key>' animations overran its audio by Xs` for every line whose animations ran long,
  and finally `video: <path> <seconds>s`.
- `sheet.py <video> [frames]`: writes `output/sheet.png`, a timestamped contact sheet. **Read it.**

scene.py starts with:

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common.narrated import *  # noqa: E402,F403
```

## How a video is structured

Beats, each one `self.say("key")` followed by the animations that play under that line:

1. **intro** - what the problem is about, with a picture (images/ props or shapes), not just text.
2. **problem** - the exact task + the example input you'll use. Pick a small example (5-7 elements)
   that exercises every case of the algorithm (e.g. a match, a mismatch, a lookup that fails).
3. **brute force** (short) - why the naive way is slow, with its complexity.
4. **insight** - the one idea that makes the fast solution work, shown on part of the example.
5. **setup** - the data structure (DP table, stack, pointers, heap…) laid out on screen.
6. **walkthrough** - every step on the example. Narrate the first few slowly, later ones faster;
   a line can cover several quick steps.
7. **answer** - highlight the result, tie it back to the intro if possible.
8. **complexity** - `complexity_card(...)`, Write it in.
9. **outro** - one question for the comments (a follow-up / optimization).

## Notes from the user

`request.md` may have notes: tips, tricks, edge cases, features ("mention the O(1) space trick",
"show what happens with duplicates", "add a code snippet at the end", "use a female voice"). **Every note
must visibly and audibly show up in the video**: its own beat if it's substantial, otherwise folded into
the closest beat. Notes under a later `## More notes` heading are revisions to an existing video: change
only what they ask for and keep everything else.

## Narration

- Spoken, plain English. Short sentences. Say what's on screen as it happens.
- Spell letters as capitals separated by spaces ("A B A") so TTS says letters; write "O of n squared",
  not "O(n^2)". Don't use symbols or code in LINES.
- Each key's animations must fit inside its line: keep `[timing]` overruns under ~0.5s (split a long
  line in two, shorten run_times, or trim animations). Total 90-150 seconds.
- Voices: `am_michael` (default), `af_heart` (female), or any Kokoro voice.

## Visual style (copy from the examples)

- Default dark background. Titles `Text(..., font_size=56-64)`; on-screen labels 28-40.
- Cells: `tile()` (yellow fill, red border, black text). True/match `TRUE_C`, false/mismatch `FALSE_C`,
  focus `YELLOW`/`BLUE`, the answer `PURE_GREEN`.
- Frame is 14.2 × 8 units, x ∈ [-7.1, 7.1], y ∈ [-4, 4]. Keep everything inside x ∈ [-6.8, 6.8].
- Left side for the structure, right side (x ≈ 3-6) for a panel: formula/rule, current value, counter.
- Unicode in `Text` is fine (², ³, ≤, →, −). Text has no LaTeX.
- ManimGL, not ManimCE: `self.play()` takes no `path_arc`; images are `ImageMobject` (use `self.image`);
  `ImageMobject` must go in a `Group`, not a `VGroup`; use `Group(*self.mobjects)` to fade everything.
- Clear the screen between big sections; nothing should overlap. Text over a busy area is a bug.

## Caption and thumbnail (the video gets uploaded to YouTube and TikTok)

`caption.txt`, three paragraphs separated by blank lines:

```
Two Sum Explained Visually | LeetCode 1
#leetcode #coding #programming #algorithms #datastructures #codinginterview #hashmap
Why sorting breaks Two Sum, and how a hash map finds the pair in one pass. Example walkthrough, then O(n) time and space.
```

1. Title, under 90 characters: "<Problem> Explained Visually | LeetCode <number>" or a sharper hook. No "#Shorts".
2. 5-8 hashtags on one line; include the technique (#dynamicprogramming, #stack, #twopointers...).
3. One or two sentences: what the video shows. Mention the user's notes if they're a selling point.

In `narration.py` set `THUMBNAIL_AT = <seconds>`: a moment mid-walkthrough with the structure full of
color and nothing mid-fade (check it on the contact sheet). Default is 40% in.

## Checking your work (required)

1. `content/leetcode/common/build.sh content/leetcode/<slug>`: fix every error and every `[timing]` overrun > 0.5s.
2. `.venv/bin/python content/leetcode/common/sheet.py content/leetcode/<slug>/output/<Scene>.mp4 15` and Read the
   sheet. Fix overlapping/cut-off text, empty frames, unreadable labels. Take a sheet of a narrower time
   range by extracting frames yourself with ffmpeg if something is unclear.
3. Check the algorithm's numbers on screen are right (run the actual algorithm on your example in your
   head or in scene.py itself and assert).
4. Repeat until clean.
