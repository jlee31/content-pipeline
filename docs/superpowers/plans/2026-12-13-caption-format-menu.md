# Caption Format Menu Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** New GTA memes pick one of five caption formats, and the 67 clips from `2026-12-13 00-14-00` are deleted and either re-captioned or removed.

**Architecture:** `docs/guides/CAPTIONS.md` is the menu automemes reads. `format:` on a meme is a label the parser keeps and does not enforce. The 67 rendered videos are deleted first, then each source range is watched and either rewritten or the meme file is deleted.

**Tech Stack:** Python, pytest, the existing `storypipe meme` renderer, `AGENTS.md` as the automemes instruction.

## Global Constraints

- Seed formats, exact slugs: `event-hook`, `short-reaction`, `reaction-face`, `loose-chaos`, `relatable-setup`.
- Do not reject caption text in code, including "me when" and "pov".
- Missing `format` still parses.
- Do not build the winner scrape or edit `assets/trending/briefs/`. Another agent owns that.
- Do not copy reel-studio doctrine into this repo.
- Do not mark anything posted. Do not touch review ids that do not start with `2026-12-13-00-14-00-`.
- Re-caption the 67 only after `CAPTIONS.md` is the menu.

---

### Task 1: Keep a format label on a meme

**Files:**
- Modify: `storypipe/meme.py` (`KEYS` and the dict `parse` returns)
- Test: `tests/test_meme_cc.py`

**Interfaces:**
- Consumes: `meme.parse(path) -> dict` as it exists today
- Produces: `parse(...)["format"]` is `""` when the header omits `format` or leaves it blank, and the stripped label when `format:` has a value

- [ ] **Step 1: Write the failing test**

Add this test to `tests/test_meme_cc.py` after `test_parse_reads_and_validates_cc`:

```python
def test_parse_keeps_format_label_and_defaults_blank(tmp_path):
    labeled = write(tmp_path / "labeled.md", "clip: x\nstart: 0\nend: 5\nformat: event-hook\n---\n")
    assert meme.parse(labeled)["format"] == "event-hook"

    missing = write(tmp_path / "missing.md", "clip: x\nstart: 0\nend: 5\n---\n")
    assert meme.parse(missing)["format"] == ""

    blank = write(tmp_path / "blank.md", "clip: x\nstart: 0\nend: 5\nformat:\n---\n")
    assert meme.parse(blank)["format"] == ""
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_meme_cc.py::test_parse_keeps_format_label_and_defaults_blank -v`

Expected: FAIL because `format` is not a key on the parsed meme.

- [ ] **Step 3: Write the minimal implementation**

In `storypipe/meme.py`, add `"format"` to `KEYS`. In the dict `parse` returns, add:

```python
"format": f.get("format", ""),
```

A blank `format:` is already skipped by `if key.strip().lower() in KEYS and value`, so it falls through to `""`. Do not validate the slug.

- [ ] **Step 4: Run the test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_meme_cc.py::test_parse_keeps_format_label_and_defaults_blank tests/test_pipeline.py::test_meme_parse -q`

Expected: PASS

- [ ] **Step 5: Commit**

```bash
git add storypipe/meme.py tests/test_meme_cc.py
git commit -m "Keep a meme format label without rejecting caption text."
```

---

### Task 2: Point automemes at the format menu

**Files:**
- Create: replace the body of `docs/guides/CAPTIONS.md`
- Modify: `AGENTS.md` (the Captions paragraph, about lines 183-188)
- Modify: `storypipe/agent.py` (`MEMES_PROMPT`)
- Test: `tests/test_automemes.py`

**Interfaces:**
- Consumes: the five slugs from Task 1's label, which this task does not parse
- Produces: `agent.MEMES_PROMPT` tells the writer to read `docs/guides/CAPTIONS.md`, set `format:`, and drop a clip when no format fits

- [ ] **Step 1: Write the failing test**

Add to `tests/test_automemes.py`:

```python
def test_memes_prompt_points_at_the_caption_menu():
    from storypipe import agent
    prompt = agent.MEMES_PROMPT
    assert "docs/guides/CAPTIONS.md" in prompt
    assert "format:" in prompt
    assert "me when" not in prompt
```

- [ ] **Step 2: Run the test to verify it fails**

Run: `.venv/bin/python -m pytest tests/test_automemes.py::test_memes_prompt_points_at_the_caption_menu -v`

Expected: FAIL because `MEMES_PROMPT` does not mention `docs/guides/CAPTIONS.md`.

- [ ] **Step 3: Replace `docs/guides/CAPTIONS.md` with the seed menu**

```markdown
# Caption menu

Automemes reads this file before writing a caption. Pick one format the frames support. Write a few candidates in more than one format and keep the one a stranger could check against the picture. Drop the clip when none of these fits.

The words have to be true of this footage. A format that needs a joke the frames do not show is the wrong format.

No real people's names, no slurs, nothing about a real tragedy. One caption for the clip. Timed beats stay optional and short, and only when they mark the payoff that format is about. `cc:` is a look, not a format.

## event-hook

Name the specific thing in the game and hold the payoff. The situation is already visible in the first second.

- Have you been arrested in Capri yet. The cops don't arrest you, they…
- This trunk did not have cash in it

## short-reaction

A few words aimed at a real fail. Use a character's name only when that character is on screen.

- ain't no way
- ohh noooo Jason

## reaction-face

The face is the joke. The caption is tiny or empty. The face has to match what just happened.

- (no caption, Dafoe looking up as the car lands on its nose)
- huh

## loose-chaos

One line over a clip that keeps topping itself.

- this intersection is not letting anyone leave
- the chase picked up a boat

## relatable-setup

"me when", "POV", "when the … says", "nobody: / me:", "my … after". Only when a stranger could match the caption to the picture.

- me showing off my parallel parking
- pov: you take your eyes off the road for one second

## From winners

No brief applied yet.
```

- [ ] **Step 4: Replace the Captions paragraph in `AGENTS.md`**

Replace the paragraph that begins `**Captions:** a relatable setup` with:

```markdown
**Captions:** read `docs/guides/CAPTIONS.md` and pick one format the frames support. Set `format:` to that slug. Drop the clip when none of the formats fits. Several memes can use the same moment when they are different formats; give each its own file. Beats: at most 2, 1-3 words, ALL CAPS, timed on the payoff that format is about. No real people's names, no slurs, nothing about real tragedies.
```

- [ ] **Step 5: Point `MEMES_PROMPT` at the menu**

In `storypipe/agent.py`, replace step 3 of `MEMES_PROMPT` (the line that starts `3. Write content/gta/memes`) with:

```python
3. Read docs/guides/CAPTIONS.md. Write content/gta/memes/<short-name>.md per AGENTS.md. Set format: to the one format the frames support. Drop the clip when none fits. 8-20 seconds, at most 2 beats. Don't overwrite
   an existing content/gta/memes/ file; pick another name. Several formats on one moment are fine (own files).
```

Keep the rest of `MEMES_PROMPT` as it is. Do not change the drafts-only prompt. It still leaves the caption empty and may omit `format`.

- [ ] **Step 6: Run the test to verify it passes**

Run: `.venv/bin/python -m pytest tests/test_automemes.py::test_memes_prompt_points_at_the_caption_menu -q`

Expected: PASS

- [ ] **Step 7: Commit**

```bash
git add docs/guides/CAPTIONS.md AGENTS.md storypipe/agent.py tests/test_automemes.py
git commit -m "Point automemes at the caption format menu."
```

---

### Task 3: Delete and re-caption the 67 clips

**Files:**
- Modify or delete: `content/gta/memes/2026-12-13-00-14-00-*.md` (67 files)
- Delete: `output/review/2026-12-13-00-14-00-*.mp4`, `.jpg`, and `.txt`

**Interfaces:**
- Consumes: the menu written in Task 2, and `format` from Task 1
- Produces: zero review files for a deleted meme; each surviving meme has a non-empty `format:` whose caption is true of the peeked frames, and a new `output/review/<id>.*` from `storypipe meme`

- [ ] **Step 1: Delete the rendered files**

```bash
rm -f output/review/2026-12-13-00-14-00-*.*
```

Expected: `ls output/review/2026-12-13-00-14-00-*` prints no matches. Other review ids are still there.

- [ ] **Step 2: Judge each meme**

For each `content/gta/memes/2026-12-13-00-14-00-*.md`, read `clip`, `start`, and `end`, then run:

```bash
.venv/bin/python -m storypipe peek "<clip>" <start> <end>
```

Read the sheet. Pick one slug from `docs/guides/CAPTIONS.md` only when a stranger could check that caption against the first second of the range.

If one fits, rewrite the file: set `format:` to that slug, replace `caption:`, and delete reaction lines and beats that do not serve that format. Keep `clip`, `start`, and `end` unless the payoff is outside the first second, in which case move `start` so the event is visible immediately and keep the same payoff inside `end`.

If none fits, delete the meme file.

- [ ] **Step 3: Render the survivors**

For each meme file that remains:

```bash
.venv/bin/python -m storypipe meme content/gta/memes/<file>.md
```

Expected: `output/review/<id>.mp4` exists, and the caption in `output/review/<id>.txt` is the new caption.

- [ ] **Step 4: Check the batch**

```bash
.venv/bin/python - <<'PY'
from pathlib import Path
memes = list(Path("content/gta/memes").glob("2026-12-13-00-14-00-*.md"))
missing = []
for p in memes:
    text = p.read_text()
    if "format:" not in text.split("---", 1)[0]:
        missing.append(p.name)
    stem = p.stem
    if not (Path("output/review") / f"{stem}.mp4").exists():
        missing.append(stem + " not rendered")
print(f"kept {len(memes)}")
print("problems", missing)
PY
```

Expected: `problems []`. `kept` may be a small number. Every deleted stem has no `output/review/<stem>.*`.

- [ ] **Step 5: Commit**

```bash
git add content/gta/memes output/review
git commit -m "Re-caption the December 13 clips and drop the ones no format fits."
```

Rendered mp4 files may be gitignored. Commit the meme markdown either way. Do not `git add -f` review videos if `output/review/` is ignored.
