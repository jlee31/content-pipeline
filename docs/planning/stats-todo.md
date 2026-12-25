# Todo: T9 YouTube stats

Design, acceptance criteria and verification: `docs/planning/stats-plan.md`.

## Phase 1: numbers we can get today (no re-consent)
- [x] T9.1 `stats pull`: Data API videos.list → `stats` rows (views, likes, comments, privacy, duration) + `stats` table
- [x] T9.2 Features join: hook, words, voice, speed and background per story, caption and layout per meme. `stats --json` includes group averages.
- [x] T9.3 Storydesk Stats tab with sortable rows, group averages, Pull now, and last-pull time
- [ ] **Checkpoint A:** user reviews the Stats view with real numbers

## Phase 2: retention
- [x] T9.4 Analytics scopes, account re-consent, engaged views, average watch metrics and the retention curve with the estimated three-second watch ratio
- [x] T9.5 `stats link`: match hand-posted IDs to channel uploads by unique exact title (`--dry-run` first)
- [x] T9.6 Auto-pull on opening Stats when the last pull is at least 20 hours old
- [ ] Verify a live pull against YouTube Studio after re-consenting the Stories and GTA logins.
- [ ] **Checkpoint B:** a week of data; are the group differences usable for T10?
