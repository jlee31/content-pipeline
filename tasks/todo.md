# Todo: autonomous storypipe agent

See `tasks/plan.md` for design, acceptance criteria and verification.

## Phase 1: foundation and better clips
- [ ] T1 SQLite state store (`db.py`, import existing files, `storypipe status`)
- [ ] T2 Map / menu / loading detector in `scan` (keyframe pass; ≥30 of 37 false moments gone, 7 real kept)
- [ ] T3 Death/fail lead-ins (window = peak−18s…peak+2s for WASTED/FAILED)
- [ ] **Checkpoint A:** re-scan the 3h recording, user reviews the new moment list

## Phase 2: judge and loop
- [ ] T4 `storypipe judge <recording>`: grids → `claude -p` JSON → validated `memes/*.md` → render
- [ ] T5 `storypipe agent` orchestrator (steps, lock, budget, run log, `--dry-run`, `--only`)
- [ ] T6 `storypipe schedule install|uninstall|status` (launchd daily 03:00, stats in the same run)
- [ ] **Checkpoint B:** one full unattended cycle on a real story + recording

## Phase 3: approval and publishing
- [ ] T7 ntfy morning digest + per-item Approve/Reject (HMAC), approvals step, storydesk `u`=approve / `x`=reject
- [ ] T8 Publishing: 1 approved video per day, private until Google verification, retries
- [ ] **Checkpoint C:** approve 2 videos from the phone, one uploads today and one tomorrow (private)

## Phase 4: learning loop
- [ ] T9 YouTube Analytics stats pull + storydesk stats view
- [ ] T10 Weekly WRITING.md proposal (evidence table + diff, applied only on approval)

## Phase 5: story intake
- [ ] T11 `fetch --web`: scrape reprinted Reddit stories from article sites into `stories/`

## Waiting on you
- [x] Answer the 5 open questions (decisions recorded in `tasks/plan.md`)
- [ ] Later: Google OAuth verification, only after Checkpoint C shows it's worth it
