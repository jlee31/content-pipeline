---
name: project-goals
description: Mission, priority order, and verification bars for storypipe work.
---

# Project Goals

**Mission.** Turn Reddit stories into vertical narrated shorts and GTA 6 footage into viral gameplay clips. Success is views; retention predicts them.

**Priority order.** (1) Viewer keeps watching — hook, payoff timing, length in range. (2) Editorial honesty — poster's facts and voice; no invented events. (3) Shipable `output/review/` that matches format rules. (4) Agent/UI ergonomics that make the next render safer. (5) Refactors that do not risk retention or honesty.

**Verification bars.** Run `make check` yourself; paste real Go and Python output, never a summary count. Before done: break one dependent line, confirm a test goes red, revert. List what tests do not cover. UI changes need a marked-up screenshot from the running app. New UI-visible `work/` folders belong on the `/file/` allowlist in `server.go`. Stop/push hooks re-run the same checks — failures block.
