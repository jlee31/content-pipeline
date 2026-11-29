# Todo: autonomous storypipe agent

See `tasks/plan.md` for design, acceptance criteria and verification.

## Phase 1: foundation and better clips
- [x] T1 SQLite state store (`db.py`, import existing files, `storypipe status`)
- [~] T2 DROPPED (2026-11-23): cheap frame features removed at most 16 of 31 menus (see plan); the T4 judge skips menus instead
- [x] T3 Death/fail lead-ins (window = peak−18s…peak+2s for WASTED/FAILED)
- [ ] **Checkpoint A:** re-scan the 3h recording, user reviews the new moment list

## Phase 2: judge and loop
- [ ] T4 `storypipe judge <recording>`: grids → `claude -p` JSON → validated `memes/*.md` → render
- [ ] T5 `storypipe agent` orchestrator (steps, lock, budget, run log, `--dry-run`, `--only`)
- [ ] T6 `storypipe schedule install|uninstall|status` (launchd: heavy job daily 03:00 + poll job every 20 min)
- [ ] **Checkpoint B:** one full unattended cycle on a real story + recording

## Phase 3: approval and publishing
- [ ] T7 ntfy morning digest (preview <15 MB) + Approve/Reject (HMAC over id+action+mp4 hash), approvals step, storydesk `u`=approve / `x`=reject
- [ ] T8 Publishing: 1 approved video per day, private (user publishes by hand), retries
- [ ] **Checkpoint C:** approve 2 videos from the phone, one uploads today and one tomorrow (private)

## Phase 4: learning loop
- [ ] T9 YouTube Analytics stats pull + storydesk stats view
- [ ] T10 Weekly WRITING.md proposal (evidence table + diff, applied only on approval)

## Phase 5: story intake
- [ ] T11 `fetch --web`: scrape reprinted Reddit stories from article sites into `stories/`

## Waiting on you
- [x] Answer the 5 open questions (decisions recorded in `tasks/plan.md`)
- [ ] Later: YouTube API audit (only if you ever want API uploads public); `pmset` wake only if the first real run shows the Mac sleeping through 03:00

## Cross-cutting (from review, 2026-11-23)
- [x] Auto agent can't upload/mark posted (agent.py allow/deny lists)
- [ ] Reconcile step at start of every run (reuse `db.import_existing`; files win; flag missing mp4s)
- [ ] Stop the run cleanly on a `claude -p` usage limit
- [ ] T2 labels: `tests/fixtures/scan_labels.json` (7 real / 31 menu / 10 gameplay) reviewed by user
