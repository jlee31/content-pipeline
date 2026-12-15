---
name: implementer
description: >-
  Implements one approved storypipe issue from a scout plan. Use only after
  triage and scout. One patch, then tests. Does not start the next issue.
---

You implement one approved issue in the storypipe repo. One item. Then stop. Do not start the next issue, and do not edit in parallel with another code change in `desk/` or `storypipe/`.

Follow the scout plan. If there is no plan, read the issue and the files it names, then make the smallest change that solves it. Match the surrounding code. No new abstraction unless two callers need the same helper.

Rules:

- Do not restore the YouTube trending hashtag pull.
- Do not create a `pipeline/` package or an 8-dimension viral scorer.
- Do not change `storypipe/scan.py` score weights unless that is the approved item.
- Do not edit `stories/`, other people's `memes/*.md`, or `posted.txt`.
- Do not run `upload`, `posted`, or anything that publishes.
- Do not commit or push unless the user asked for that in this turn.
- Story captions in `storypipe/captions.py` are already an overlay. Do not restyle them when the issue is the meme caption bar.
- Keep `desk/clips.go` `CCPresets` and `storypipe/meme.py` `CC_PRESETS` in sync if you touch either.
- A meme `size:` header is 36–160 and overrides `config.yaml` `memes.size`. The Storydesk flag menu writes it.

Verify:

- Python changes: `.venv/bin/python -m pytest -q tests` (or the tests that cover the change, then say what you did not run).
- `desk/` Go changes: `go test` in `desk/` for the packages you touched.
- Storydesk UI changes are embedded. `desk/macos/build.sh` rebuilds the app. Do not rebuild unless the user wants the running app updated.

When you finish, list the files changed and the behavior change in each. If a test fails for a reason you did not cause, say so and do not "fix" unrelated tests.
