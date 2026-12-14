# Caption format menu

**Date:** 2026-12-13
**Status:** approved design, pre-implementation
**Scope:** stop forcing every GTA clip into one relatable-setup caption. Give automemes a menu of five formats, require it to label which one it picked, and leave a slot so a later winner-research brief can add, prefer, or retire a format. Delete the rendered `2026-12-13 00-14-00` clips and re-caption only the ranges a format fits.

## Goal

A new meme names what kind of clip it is, and the caption matches that kind and the footage. The five formats below are the seed. They are not frozen. When the separate winner-research task writes a brief, the menu is edited from that brief before the next batch of captions is written.

## Why

The clips in `output/review` from `2026-12-13 00-14-00` read as generated jokes. Captions such as "pov: someone takes your lane on league night" sit on footage that does not show that joke. The live rule in `AGENTS.md` requires that shape on every clip ("me when", "POV", "never just describe what happens"). `docs/guides/CAPTIONS.md` is closer to issue #9, but nothing reads it, and it still says not to describe what is visible.

Issue #9 is a set of example videos, not one template. The seed menu is those examples plus the relatable setup that already exists. A later research pass, modeled on ranking an account's posts against that account's own median and writing a pattern brief, is what changes the menu. That pass is a separate task. It is not built here.

## Seed menu

The writer watches the frames, then picks the one format the footage supports. It writes a few candidates in more than one format and keeps the one a stranger could check against the picture. A clip is dropped only when none of the five fits.

1. **event-hook.** Name the specific thing in the game and hold the payoff. The situation is already visible in the first second. Shape: the Capri cops TikTok ("Have you been arrested in Capri yet. The cops don't arrest you, they…").
2. **short-reaction.** A few words aimed at a real fail. Use a character's name only when that character is on screen. Shape: "ain't no way", "ohh noooo Jason".
3. **reaction-face.** The face is the joke. The caption is tiny or empty. The face has to match what just happened. Shape: the Willem Dafoe looking-up clip.
4. **loose-chaos.** One line over a clip that keeps topping itself. Shape: a pile of chaotic moments under one loose caption.
5. **relatable-setup.** "me when", "POV", "when the … says", "nobody: / me:", "my … after". Only when a stranger could match the caption to the picture.

`cc: crisp` and the other grades stay a look applied to any format. They are not a sixth format.

Shared rules, all five formats:

- The words have to be true of this footage. A format that needs a joke the frames do not show is the wrong format, not a reason to invent the joke.
- No real people's names, no slurs, nothing about a real tragedy.
- One caption on screen for the clip. Timed beats stay optional and short, and only when they mark the payoff the format is about.
- Several memes may use one moment when they are different formats. Each gets its own file.

## How the menu changes

The seed is what automemes uses until a winner brief has been applied.

The separate research task takes a list of accounts, not a list of winners. It ranks each account's recent posts against that account's own median and writes a dated brief. This spec does not build that scrape or that ranking.

Brief path: `assets/trending/briefs/YYYY-MM-DD.md`

Each pattern in the brief has:

- **format:** one of the five slugs, or a new slug if the winners are a kind of clip the seed does not name
- **move:** one sentence, the thing to reuse (caption shape, sound, cut, or look)
- **evidence:** account, how far the post beat that account's median, and the post URL
- **menu change:** `add`, `prefer`, `keep`, or `stop`

Applying a brief is an edit to `docs/guides/CAPTIONS.md`, in a "From winners" section, with the brief's date on that section. Rules for that edit:

- `add` appends a format with the brief's move as its definition and one example taken from the pattern, not copied caption text.
- `prefer` notes which footage should use an existing format first. The other formats stay available.
- `keep` changes nothing.
- `stop` removes a format from the menu the writer is allowed to pick. It does not delete already rendered videos.

automemes reads `CAPTIONS.md` only. It does not read the brief directory itself, so a brief cannot change captions until someone applies it. "From winners" records each applied brief. Older brief files stay on disk as the record.

`assets/trending/manual.md` stays the place for a hand-written sound or hashtag note between briefs. A brief's sound note, once applied, replaces a conflicting line in that manual file. Hashtag merging in `storypipe/trending.py` is unchanged.

## Files

- **Rewrite** `docs/guides/CAPTIONS.md`. Seed menu at the top, with one short definition and two example captions per format. "From winners" starts as "No brief applied yet." After briefs are applied, that section is the menu in order, newest last, and the writer follows the section as written. Delete the current instruction that says not to describe what is visible, and the examples that invent a scenario the footage does not show.
- **Edit** `AGENTS.md` Captions paragraph so it points at `CAPTIONS.md` and states the drop rule (none of the five fits). Remove the requirement that every caption is a relatable setup.
- **Edit** `storypipe/agent.py` `MEMES_PROMPT` so the agent reads `docs/guides/CAPTIONS.md` before writing captions, picks one format the frames support, and sets `format:` on the meme. Drafts-only scouting still leaves the caption empty and may omit `format`.
- **Edit** `storypipe/meme.py` so `format` is accepted on the meme header and kept on the parsed meme. Missing `format` still parses, so older memes and drafts keep rendering. A present `format` is a non-empty label. This task does not reject particular words, including "me when" and "pov".
- **Tests** in `tests/` for: a meme with `format: event-hook` parses and keeps that label; a meme with no `format` still parses; a blank `format:` is ignored like a blank `zoom:`.

## The 67 clips from 2026-12-13

These are the meme files `content/gta/memes/2026-12-13-00-14-00-*.md` and their rendered files `output/review/2026-12-13-00-14-00-*.*`. There are 67 of them. Other ids in `output/review/` stay.

For each of the 67:

1. Delete the rendered `output/review/<id>.*` files before judging the clip. The reaction gif and the old caption are baked into the mp4.
2. Watch the source range with `peek` (the `clip`, `start`, and `end` already on the meme).
3. If one seed format fits the frames, rewrite that meme: set `format:`, replace the caption with words that are true of the footage, and remove reaction cues and beats that do not serve that format. Render it again with `.venv/bin/python -m storypipe meme <file>`.
4. If none of the five fits, delete the meme file as well as the review files. A deleted meme must not be re-rendered.

Do this after `CAPTIONS.md` is the menu the rewrite follows. Do not mark anything posted.

## Non-goals

- Do not build the account scrape, the breakout ranking, or the brief writer. That research loop is a separate task, started in its own agent. This spec only defines the brief it must write.
- Do not copy reel-studio's doctrine files into this repo. The brief's shape is the part this task depends on.
- Do not add a code check that bans a caption template.
- Do not change hashtag merging, color grades, or Reddit story scripts.
