# Inference layer: measure, then speed up

## Why
The LLM layer (`storypipe/llm.py`) routes well and falls back when a usage limit is reached. Nothing measures whether
its judgments are good. Prompt or model changes are guesses. Scout vs legacy has waited on a blind review.
Every call also starts a CLI process, the model has to open each image with Read, and sheet batches run one at a time.

## Goals
- A labeled clip set and an `eval` command that scores the rubric reviewer against it in minutes.
- Settle `agents.automemes_mode` (scout vs legacy) with the eval plus Storydesk's blind comparison.
- Name each automemes step, and let each step use its own model per provider.
- One retry policy inside `llm.ask` (bad format once, timeout once) instead of per-caller loops.
- Review sheet batches in parallel.

## Non-goals
- Calling the Anthropic API directly (per-token billing instead of the subscription). Revisit after the eval shows
  where time goes.
- Caption quality evals. The Creative Learning work (`2026-12-11-creative-learning-design.md`) measures captions
  against real views.
- Parallel scout keepers. They share draft names and render state.

## Anti-goals
- An eval that passes because the labels came from the model being scored. Labels are the user's keep/skip calls.
- Hidden model changes. A step's model shows in `usage` and in the review fingerprint, so changing it re-reviews.

## Decisions
- Step names: `automemes.review`, `automemes.flag`, `automemes.locate`, `automemes.cut`, `automemes.captions`.
  The part before the dot is the parent task. Config lookups for the provider fall back to the parent.
- Per-step models: `agents.models.<provider>.<step>`. Used only when the chosen route has no explicit model.
  A `provider:model` from `--llm` or the app-wide switch always wins.
- The ledger keeps the attributed task (`automemes-scout`) and adds `step`. `usage` groups by task and step and shows seconds.
- Labels live in `evals/clips.json`. Sheets are copied to `evals/sheets/`, and both are committed so the Codex checkout can run the same eval.
- The eval uses the same batch scorer as `clip_review.review`, at the `memes.min_score` floor.
- Parallelism: `agents.parallel` (default 3) concurrent review batches. Finished batches are saved as they land.
