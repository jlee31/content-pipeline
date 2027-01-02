---
name: design-principles
description: Durable tradeoffs, defaults, and hard invariants for storypipe decisions.
---

# Design Principles

Retention is the product. Every change answers: does the viewer keep watching?

**Tradeoffs.** Stories retain via narrative buildup; GTA clips via immediate spectacle — never swap those models. Tighten real events; never invent drama or change who did what. Keep agent context short: judgment in skills, mechanics in checks and tests.

**Defaults.** Stories ~270 words at 1.5x for 45-70s; `voice: male` only when the narrator is clearly male. Clips 8-20s with payoff in the first second; long-form only when cutting guts a multi-stage escalation. Cross-layer JSON must be real Python output read by Go — no hand-typed fixtures.

**Hard invariants.** Do not weaken `scripts/check.sh`, hooks, or tests to pass. Never edit `content/reddit/stories/`. Skip tragedy-in-progress, identifiable private people, and sexual/graphic material. Stay public-safe.
