---
name: empirical-research
description: Validate pipeline heuristics, prompts, and scoring against primary data before shipping.
---

# Empirical Research

New heuristics, prompts, rubric weights, or caption formats are retention claims. Prove or falsify them with primary data before merging.

**Primary sources.** Real frame sheets and peeks from `content/gta/projects/`, not imagined payoffs. Real rendered lengths and `wc -w` on scripts. Posted performance and winner briefs when changing captions or scoring. Live repros and failing tests — not hypothetical agent stories.

**How to check.** State the claim in one sentence. Run a small before/after on unchanged footage or scripts (2–5 cases). Prefer a falsifying case — the clip or story most likely to break the rule. Keep the change only if project-goals still hold and checks stay green. If lift is zero, delete the rule; skills earn their tokens or go.
