# Storypipe checklist

[AGENTS.md](../../AGENTS.md) describes the current workflow. [plan.md](plan.md) records the original automation proposal.

## In use

- [x] SQLite state and `storypipe status`. Pipeline commands check file state at startup, reconcile entries from `posted.txt`, review MP4s, and `work/published.json`, and flag missing media or unresolved discrepancies.
- [x] Clip scouting. Scan and rubric review find candidates, and `automemes --drafts-only` sends editable picks to Storydesk. Hand-selected ranges take priority. The standalone menu detector was dropped after testing.
- [x] Manual review and posting. Storydesk Review uploads to YouTube or TikTok by platform and keeps the review files until both succeed. Use `posted <id>` after posting manually to clear the review files and prevent re-rendering.
- [x] YouTube story scheduling. `storypipe schedule` queues rendered stories into spaced `publishAt` slots using `publish.daily_cap` and `publish.window`. It preserves review files for manual TikTok posting and skips missing MP4s.
- [x] YouTube snapshots and retention charts in Storydesk Stats. Use `stats link --dry-run` to preview matches for hand-posted videos.

## Open

- [ ] Review clip picks from a full recording against hand flags and document missed payoffs and false positives.
- [ ] Verify live YouTube Analytics after granting the new scope, then use retention data to propose updates to the writing guide.
- [ ] Revisit the planned unattended runner, launchd setup, and phone approval if those workflows are needed.
- [ ] Revisit web-based story intake if Reddit API intake needs a fallback.
