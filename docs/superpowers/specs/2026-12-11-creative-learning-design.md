# Creative Learning v1: design

Builds on `spec.md` (product spec). This is the first release, scoped to the data that exists.

## Why

Goal is views. The user is posting to reach ~100 units by 2026-12-31 (24 linked today, all GTA memes) and
wants those uploads to teach something: which creative choices are associated with more views. The product
loop is observe → pattern → test → measure.

## What the data allows (2026-12-11)

- 31 linked YouTube videos: 24 memes (gta account) and 7 stories (stories account). The stories have never
  been snapshotted: the `stories` account's token fails with `RefreshError`, logged only in pull output.
- Memes: Median ~900 views; spread is wide (ln-sd ≈ 1–1.9).
- 2 snapshot days (12-07, 12-11). No consistent-age view counts exist yet.
- Analytics (engaged views, avg view %, retention) is empty for every video: the last pull returned
  `HTTP 403 accessNotConfigured`, i.e. the YouTube Analytics API is not enabled in the Google Cloud project.
- Snapshots are pulled only when the Storydesk UI loads the Stats view and the last pull is ≥20h old.

Sample size reality: to call a difference between two groups, roughly 13 per group for a 3× gap, ~35 for 2×,
~90 for 1.5×. 100 videos can find big wins in a deliberate 2-arm test, not subtle ones, and cannot support a
ranking model.

## Goals

1. Every upload gets view counts at consistent ages (day 1, 3, 7) without the user doing anything.
2. Analytics/retention starts flowing (user enables the API; Stats explains the fix).
3. The user can declare a test ("when… vs me… captions"), and memes posted during it are grouped
   automatically; Learn shows the running comparison with counts and an honest confidence label.
4. A descriptive per-pattern table for memes (all public memes, not just test ones) with n and confidence.
5. Stories and memes never share a comparison.

## Non-goals (v1)

- Candidate ranking / predictive model (spec's "later release").
- Auto-generated suggestions. The user picks the test; the app measures it.
- Story hook classification (no published stories yet). Stories get an empty-state section that reuses the
  same machinery once story uploads exist.
- TikTok metrics.

## Anti-goals

- Any label that reads like a winner when n is small. "Too early" must be the default state.
- Comparing lifetime views of a 2-day-old video with a 3-week-old one.
- Requiring the user to hand-tag every meme.
- A test whose arms end up lopsided because nothing told the caption writer which arm was next.

## Approaches considered

- **A. Data first, UI later.** Fix collection, ship Learn when data exists. Real numbers, nothing visible for weeks.
- **B. Full spec v1 now.** Pattern cards, suggestions, feedback. Mostly empty states with 24 videos.
- **C. Test log.** User-declared experiments measured as videos land. Useful at small n.
- **Picked: A + C** (user agreed). Collection fixes plus a test log and a simple pattern table; the broader
  pattern cards and suggestions come once volume exists.

## Design

### 1. Collection (storypipe/stats.py, desk/stats.go)

- **Scheduled pulls:** the Storydesk server (long-running; jobs already survive closing the app) runs a
  ticker that calls the existing `startStatsPull(true)` once per 20h even when the UI isn't open. On server
  start it pulls if the last pull is stale. *(Builder's call: ticker vs launchd; ticker is simpler and keeps
  one code path.)*
- **Account failures surfaced:** `pull` records per-account failures (e.g. `stories: RefreshError`) where the
  report can read them; Stats shows "Sign in again to <account>" for a failed account.
- **Analytics error surfaced:** when the latest status is `accessNotConfigured`, Stats shows "Enable the
  YouTube Analytics API in Google Cloud for this project" instead of the current "sign in again" note.
- **Views at age:** new function `views_at(snapshots, published_at, day)` returns the views from the first
  snapshot taken in `[day, day + 2]` days after publish, else `None` (incomplete). Never interpolate past the
  last snapshot; never substitute lifetime views. Report rows gain `views_d1`, `views_d3`, `views_d7`.
  Primary metric is `views_d7`; while a test is young, Learn can switch to d3 or d1.

### 2. Caption pattern (storypipe/learn.py, new)

- `caption_pattern(caption)` decides by leading words (so "me when…" is `me`; *my call*) → one of `when`, `me`, `pov`, `dialogue` (`X: "…" Y:` / `nobody: me:`),
  `reaction` (≤4 words or mostly emoji/caps exclamation), `statement` (anything else). Deterministic regex,
  unit-tested against the 24 existing captions.
- Optional `pattern:` key in the meme file overrides the classifier (add to `meme.KEYS`; validate against the
  list). Not required on any file.
- `stats.features()` includes `pattern` for memes.

### 3. Tests (experiments)

- Stored in the existing SQLite DB (`work/pipeline.db`), table `tests`:
  `id, name, kind (meme|story), field (pattern), arms (JSON list), started (date), ended (date|null),
  status (running|done|dropped), note`.
- A video belongs to a test if its kind matches, its publish date is within `[started, ended or today]`, and
  its `field` value is one of the arms. No manual assignment.
- CLI: `storypipe learn [--json]`, `storypipe learn start "<name>" --field pattern --arms when,me`,
  `storypipe learn end <id> [--dropped]`. Storydesk calls these through `/api/act` like `stats`.
- One running test per kind at a time *(builder's call; keeps assignment unambiguous)*.

### 4. Comparison math

- Per arm: n (with metric), n pending (too young), median of the metric, and the list of videos.
- Effect: ratio of arm medians. Confidence via bootstrap (2,000 resamples, fixed seed) of the median ratio on
  log views → 80% interval.
- Labels: `too early` (any arm < 10 measured), `leaning <arm>` (interval excludes 1, smallest arm < 30),
  `<arm> ahead` (interval excludes 1, both ≥ 30), `no clear difference` (otherwise, both ≥ 10).
- Wording is always associative: "Among N memes in this test, *when…* captions had a higher median 7-day
  views (1,240 vs 610)." Never "causes" / "best".

### 5. Learn view (desk/ui/stats.js)

A "Learn" sub-tab inside Stats, two sections:

```
Learn                         [Memes | Stories]       metric: [7-day views ▾]
┌ Current test: when… vs me… captions   started Dec 12 · day 5 ─────────────┐
│ when…  n=9 (+4 pending)  median 1,240   ▇▇▇▇▇▇▇▇                           │
│ me…    n=8 (+3 pending)  median   610   ▇▇▇▇                               │
│ Too early: needs 10+ measured per side.            [End test] [Drop]       │
└────────────────────────────────────────────────────────────────────────────┘
Caption patterns (all public memes)
  pattern    n   median 7d   confidence     examples
  me…       11       910     too early      me chasing the guy… ▸
  when…      8       780     too early      when your boss calls… ▸
Past tests ▸
[Start a test]  field: caption pattern   arms: [when] [me] [pov] …
```

Clicking a pattern or arm expands its videos (caption, age, d1/d3/d7 views, avg view % when available).
Stories tab: same layout, empty state "No published stories yet."

### 6. Steering captions into test arms (user chose: scout + UI hint)

`learn.next_arm(kind)` returns the arm with the fewest videos so far (posted + rendered + drafted during the
running test; ties in arm order), or `None` when no test runs. Every caption path uses it:

- **Scout** (`storypipe/scout.py` `captions()`): when a test runs, the prompt names the required arm and
  `caption_pattern` filters the five options to that arm; if none qualify, scout retries once, then keeps its best
  and logs "off-arm". A runner-up meme is kept only if it falls in some arm of the test (it counts there). The
  lifetime-view "top examples" are dropped from the prompt while a test runs, so past winners don't bias the arms.
- **Legacy automemes**: AGENTS.md Captions section gains the rule (read `storypipe learn --json`, use `next_arm`).
- **Storydesk Memes panel**: while a test runs, the caption box shows "Test: next is *when…*" and, live as the
  user types, which pattern the caption falls into (via a small `learn pattern "<text>"` call or a JS port of the
  regex; builder's call, but both must share test cases).

## User actions (not code)

- Sign in again to the `stories` YouTube account (Storydesk → YouTube Accounts).

- Enable "YouTube Analytics API" in the Google Cloud project used for uploads (fixes the 403).
- Posting cadence: ~4/day to reach 100 by 12-31; videos need to be up by ~12-24 to have 7-day views by 12-31.

## Left to the builder

File layout inside `learn.py`, exact regexes, CSS, ticker placement in `server.go`, test fixtures.
