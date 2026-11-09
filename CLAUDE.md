# storypipe

Turns Reddit stories into vertical short-form videos (TTS over gameplay, Reddit card, word-by-word captions).
Goal: **views**. Retention is the metric — every script decision serves "does the viewer keep watching?"

## Workflow (do this every time the user adds stories)

1. User drops raw posts into `stories/` (`.md`, title on line 1, post below). Never edit these.
2. For each story without a matching script in `scripts/`, **you write the script** (rules below) to
   `scripts/<story-file-stem>.md` (multi-part: `<stem>-p1.md`, `<stem>-p2.md`).
3. Run `.venv/bin/python -m storypipe batch`. It renders every script not yet in `review/` and prints each
   video's length.
4. Any video marked LONG or SHORT: edit that script, delete its `review/<id>.*` files, and re-run `batch`.
   Repeat until every video is **45–70 seconds**. Don't report done until all are in range.
5. Report back per `~/.claude/CLAUDE.md` (short): what rendered, lengths, anything you cut that the user might
   care about, any story you skipped and why.

## Script file format

```
title: <original Reddit title, verbatim — goes in the post caption>
hook: <the opening line: shown on the Reddit card AND read aloud first>
part: 1/2                 # only for multi-part stories
source: stories/<file>.md
---
<body paragraphs, blank line between them>

<ending question>
```

## Writing the script

**Length:** 140–195 words total (hook + body + question); aim for ~165. Measured: 186 words in 10 paragraphs
rendered at 64.5s (~2.9 words/sec including pauses). More paragraphs = more pauses = longer.
Count with `wc -w` before rendering.

**Hook (most important line):** the viewer decides in 1–2 seconds. Lead with the most shocking, specific
detail or the central conflict, in first person. Concrete numbers and stakes beat vague setups.
Write 5 candidates in your head, pick the strongest. Under ~20 words.
- Good: "My parents offered me $200 a month to become my 700-pound sister's full-time nurse."
- Bad: "So this happened a few months ago and I'm still not sure how to feel."

**Body:**
- Keep the poster's facts, events, and voice. Tighten and reorder; never invent events or change who did what.
- Cut aggressively: backstory, apartment/job details that don't affect the conflict, repeated points,
  "for context", disclaimers, thank-yous, and every EDIT/UPDATE note (unless the update *is* the payoff).
- Short sentences. One idea per sentence. Paragraph = one beat. 6–9 short paragraphs.
- Build to the villain moment / escalation; save the best line for late in the video.
- Write numbers and shorthand the way they should be spoken if TTS might trip ("ten to twelve hours",
  "nursing school" instead of "BSN"). The pipeline already expands AITA/BF/MIL/(23F)-style shorthand.
- No emojis, no markdown, no parentheses.

**Ending:** one short question that makes people comment and pick a side ("So… am I the a-hole?",
"Would you have taken her in?"). If it can loop naturally into the hook, even better.

**Multi-part:** only if cutting to ~195 words would gut the story. Each part 45–70s on its own. End part 1 on
a cliffhanger mid-escalation ("And that's when my mom showed up at my work."), no ending question. Part 2+
opens with a one-line recap as its hook.

**Skip and tell the user** if a story is about real tragedy happening right now, targets an identifiable
private person, or is sexual/graphic — don't render it.

## Commands

- `.venv/bin/python -m storypipe batch` — render all new scripts
- `.venv/bin/python -m storypipe make --text scripts/<file>.md` — one script
- Single stages: `script|voice|bg|captions|card|render <id>` (ids are in `work/`); `bg <id>` re-rolls footage/music
- Tests: `.venv/bin/python -m pytest -q tests`

## Layout

- `stories/` raw posts (user's) · `scripts/` rewritten scripts (yours) · `videos/` gameplay · `music/` tracks
- `review/<id>.mp4|.jpg|.txt` finished video, thumbnail, post caption (includes required music credits)
- `config.yaml` voice, speed, captions, music volume + credits, length target
- Homebrew ffmpeg has no libass: captions are Pillow PNGs overlaid via the concat demuxer, not `.ass`.
