# Plan: YouTube stats in storypipe + Storydesk (T9)

Goal: know which hooks, lengths, voices and caption styles actually keep people watching, using real numbers
for every video posted to YouTube.

## What exists today (read before building)

- `work/pipeline.db` already has an unused `stats` table: `(item_id, day, views, avg_view_seconds, avg_view_pct, likes)`.
- `uploads` table + `work/published.json`: 23 items have a YouTube video id (all uploaded `private`; the user flips
  some to public by hand in Studio). About 10 ids in `posted.txt` have no recorded YouTube id (posted by hand).
- `publish.py`: OAuth per account (`stories`, `gta`, `lc`; tokens in `work/youtube_token_<account>.json`),
  `YT_SCOPES = [youtube]`, `yt_account(cfg, id)`, `youtube_client(..., interactive=False)` for background callers.
- Storydesk pattern (see commit 80024ff): Python command prints JSON → `desk/server.go` action shells it via
  `s.storypipe(...)` / a direct call → `desk/ui/app.js` renders a panel. Tests in `desk/server_test.go`.
- Video features survive `posted` (which deletes `output/review/` files): scripts in `content/reddit/scripts/`
  (map to ids via `ingest.from_text(f)["id"]`), memes in `content/gta/memes/<id>.md`, leet in `animations/<slug>/`.
  Video length comes from the Data API (`contentDetails.duration`), not the deleted mp4.

## Decisions

1. **Two data sources, in order.** Slice 1 uses the YouTube Data API `videos.list` (views, likes, comments,
   privacy, duration). It needs no new scope, so it works today. Slice 2 adds the YouTube Analytics API
   (average view duration, average % viewed, and the retention curve). That needs `yt-analytics.readonly`
   and one re-consent per account.
2. **Snapshots, not totals.** Write one row per `(item_id, day)`. The table already has that shape. Lifetime
   totals as of that day let us compare videos at the same age, e.g. "views at 72h".
3. **Private videos are pulled but marked.** Their numbers are ~0, so they're stored with privacy and left out of
   averages instead of skipped. That way the user can see which videos to flip to public.
4. **Retention at the hook.** Shorts live or die in the first seconds. Slice 4 stores the Analytics
   `audienceWatchRatio` curve and derives `kept_3s` (share of viewers still watching at ~3 seconds). This
   is the most direct "is the hook working" number we can get from the API.
5. **No hook-type classifier yet.** Group by things we know exactly: format (story/meme/leet), voice, speed,
   word count bucket, length bucket, bg, tts. The hook text is shown so the user can eyeball it. Classifying
   hooks with an LLM is left to T10.
6. **TikTok out of scope.** Unaudited apps can't read video stats reliably. Revisit later.

## Dependency graph

```
T9.1 Data API pull ──► T9.2 features join ──► T9.3 Storydesk stats view
        │                                          ▲
        └──► T9.4 Analytics scope + retention ─────┘ (adds columns to the same view)
T9.5 link hand-posted videos (independent; enlarges the dataset)
T9.6 daily refresh (after T9.1; picks up T9.4 automatically)
```

## Tasks

### T9.1 `storypipe stats pull`: Data API snapshot (vertical slice: API → db → CLI table)
- For every `uploads` row with platform `youtube`, group by `yt_account(cfg, id)` and call `videos.list`
  (`part=statistics,status,contentDetails`, 50 ids per call) with `youtube_client(..., interactive=False)`.
  An account with no saved login is skipped with one line, not a crash.
- Schema migration (idempotent `ALTER TABLE ... ADD COLUMN` guarded by `PRAGMA table_info`): `stats` gains
  `comments INTEGER, privacy TEXT, duration_s REAL, pulled_at TEXT`. `day` = today UTC.
- `storypipe stats` prints a table: id, privacy, age (days since upload), duration, views, likes, comments.
- *Accept:* one run writes a row for each of the 23 known YouTube uploads. A second run on the same day replaces
  those rows instead of duplicating them. Video ids that YouTube no longer returns (deleted) are listed as `gone`.
- *Verify:* pytest with a fake client (no network): batching across 50 ids, upsert per day, missing account,
  deleted video. Then one live run, spot-checking 3 videos against YouTube Studio.

### T9.2 Features join: what each video *was*
- `stats.features(cfg)` → dict per item id: `kind`, `hook`, `title`, `words` (hook+body+question), `voice`,
  `speed`, `bg`, `tts`, `part`, `long` (has `length:`), for memes `caption`, `layout`, `speed`, `audio`, `cc`.
  Built by scanning scripts (`ingest.from_text`) and meme files. Leet videos get `kind` only.
- `storypipe stats --json` prints rows joining the latest snapshot and the features (Storydesk reads this),
  plus `groups`: average views and (later) retention by kind, voice, speed, word bucket (≤250 / 250-300 / 300+),
  length bucket (<45 / 45-70 / 70+ s). Only public videos count toward the averages; each group shows its `n`.
- *Accept:* every posted story with a script has its hook and word count. Ids with no source file get
  `kind: unknown` and are still listed.
- *Verify:* pytest on fixture scripts/memes in a tmp dir; group math on hand-made rows.

### T9.3 Storydesk Stats view
- `server.go`: action `stats` runs `storypipe stats --json` (same pattern as `youtube-status`). Action `stats-pull`
  runs `stats pull` as a job.
- UI: a Stats tab with a sortable table (hook/caption, kind, privacy, age, length, views, likes, and later avg %
  viewed / kept 3s), a group-averages strip above it, a "Pull now" button, and a "last pulled" time. Private rows
  are dimmed and tagged "private: flip to public to get data".
- Rebuild with `desk/macos/build.sh` and reinstall the TUI per AGENTS.md.
- *Accept:* opening Stats shows every YouTube upload, sorting by views works, and Pull now updates the table
  when the job finishes.
- *Verify:* `go test ./...` in `desk/` (action routing and JSON pass-through with a stub command), then check it by
  hand in Storydesk.app.

**Checkpoint A:** the user looks at the Stats view with real Data API numbers and confirms the columns and groups
are the ones they want before the re-consent step.

### T9.4 Analytics API: watch time + retention
- Add `https://www.googleapis.com/auth/yt-analytics.readonly` to `YT_SCOPES`. `youtube_account_status` reports a
  new status `rescope` ("sign in again to allow analytics") when the saved token lacks the scope. The Storydesk
  accounts panel's Sign in button already covers re-consent.
- Make sure the upload path still works with old tokens until the user re-consents: load credentials with the
  token's own scopes, and only the analytics call needs the new scope.
- `stats pull` also calls `youtubeAnalytics.reports.query` per account (`ids=channel==MINE`,
  `dimensions=video`, `metrics=views,averageViewDuration,averageViewPercentage,likes`,
  `filters=video==id1,id2,...`, lifetime range) → `avg_view_seconds`, `avg_view_pct`.
- Retention: for public videos, a per-video query with `dimensions=elapsedVideoTimeRatio`,
  `metrics=audienceWatchRatio` → new table `retention(item_id, day, ratio, watch)`. Derive `kept_3s` by
  interpolating at `3 / duration_s`.
- Analytics lags ~24-48h. Empty results are normal for fresh videos and are stored as NULL, not 0.
- *Accept:* after re-consent, public videos older than 2 days have avg % viewed and kept_3s within a point or
  two of Studio. Accounts without the scope still get Data API rows plus a "rescope" note.
- *Verify:* pytest with canned Analytics responses (normal, empty, missing scope → 403); live spot-check of 3
  videos against Studio's retention graph.

### T9.5 Link hand-posted videos
- `stats link`: list each account's uploads (`channels.list mine` → uploads playlist → `playlistItems.list`) and
  match `posted.txt` ids that have no `uploads` row by exact title (from the script `title:`/meme caption,
  with `#Shorts` stripped). It records matches with `db.record_upload` and prints unmatched ids. It never guesses on
  ambiguous titles.
- *Accept:* most of the ~10 unlinked posted ids get linked. Nothing gets linked to the wrong video (the user reviews
  the printed matches).
- *Verify:* pytest on title normalization + ambiguity; live dry-run (`--dry-run`) first.

### T9.6 Daily refresh
- Storydesk server: when the Stats view opens and the last pull is >20h old, start `stats pull` in the
  background. No launchd yet: T6 (scheduling) is still open, and this avoids adding a daemon for one call.
- *Accept:* opening Storydesk on a new day refreshes stats once, and reopening it the same day doesn't.
- *Verify:* Go test with a fake clock / last-pulled value.

**Checkpoint B:** after a week of pulls, the user checks that the group averages say something usable (e.g.
voice or length differences with n ≥ 5 per side). This is the input T10 (WRITING.md proposals) needs.

## Risks

| Risk | Mitigation |
| --- | --- |
| Most videos stay private → no signal | private rows are visibly dimmed with a "flip to public" note; averages show `n` |
| Adding a scope breaks uploads for old tokens | uploads keep working on the old scope; only analytics needs the new one (T9.4 test) |
| API quota | videos.list is 1 unit per 50 ids; Analytics has its own quota; a daily pull is far under limits |
| Analytics lag shows zeros | store NULL, show "–", and label age in days |
| Small sample (≈23 videos) | show `n` everywhere; no conclusions or WRITING.md changes until T10's 15-public-video threshold |

## Open questions for the user

1. Are any of the 23 API-uploaded videos public now, or are they all still private? (That decides whether
   T9.4 shows anything this week.)
2. Do you want the `lc` (LeetCode) channel included? It has no saved login yet.
