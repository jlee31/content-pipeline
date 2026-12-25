# Clip Projects Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Codex: read AGENTS.md first. Its "Definition of done" applies to every task.

**Goal:** Turn each GTA recording the user picks into a self-contained project folder (raw recording + `memes/`, `scan/`, `cuts/`, `flags.json`), and give Storydesk's Clips tab a home view (New footage + project cards) and a per-project view.

**Architecture:** One new module per layer (`storypipe/projects.py`, `desk/projects.go`) owns the folder layout and answers "where do this recording's files go". Every existing caller that builds a `work/scan`, `work/flags`, `work/find`, `output/cuts` or `content/gta/memes` path switches to those resolvers. A recording outside any project resolves to the old paths, so nothing breaks before migration. Python is the only code that writes `project.yaml` or moves files. Go reads them and starts the Python commands.

**Tech Stack:** Python 3 (`storypipe`, pytest), Go (`desk/`, `go test`), vanilla JS UI (`desk/ui/app.js`, `app.css`).

**Spec:** `docs/superpowers/specs/2026-12-22-clip-projects-design.md`. Mockup: https://claude.ai/artifact/G2FKShwSQjH4Ub53nZaUyi

## Global Constraints

- Project root: `content/gta/projects/<slug>/`. `config.yaml` key `projects_dir: content/gta/projects`. Go const `projectsDir = "content/gta/projects"` in `desk/paths.go`, checked by `TestPathsMatchConfig`.
- Inside a project: `<recording file>` (top level), `project.yaml`, `flags.json`, `memes/`, `scan/`, `cuts/`.
- Scan files inside `scan/`: `scan.json`, `signals.npz`, frame sheets directly in `scan/` (`m01_<stamp>.jpg`…), `peek/`, `drives/`, `find.json`.
- `project.yaml` lines, in this order: `name: …`, `recording: <file name>`, `status: active|archived`, `created: YYYY-MM-DD`.
- Slug = `slugify(name)` (same rules as Go `slugify` in `desk/scan.go`: lowercase, non-alnum runs to `-`, max 40), `-2`, `-3`… on collision. It is never changed by a rename.
- Default name: from a stem `YYYY-MM-DD HH-MM-SS` → `Mon D HH:MM` (e.g. `2026-12-22 02-08-41` → `Dec 22 02:08`). Any other stem → the stem.
- Meme ids are unique across `content/gta/memes/*.md` and `content/gta/projects/*/memes/*.md`.
- `output/review/`, `posted.txt`, `work/published.json`, `work/agent/` do not move.
- Error text for Storydesk scan/find/automemes/cuts/find-clips on a recording outside a project: `Start a project for this recording first`.
- Tests: `cd desk && go test ./...` and `.venv/bin/python -m pytest -q tests`. Paste real output.
- Small commits, one per task at least.

## Review Focus

1. **Moving a recording that has memes.** After `project new`, every meme whose `clip:` named the old path must name `content/gta/projects/<slug>/<file>`, and `meme` must still render it. → Task 2 test `test_create_moves_memes_and_rewrites_clip`.
2. **A meme id that exists in both the legacy folder and a project** (or two projects). The id lookup must be deterministic and creation must never produce a duplicate. → Task 1 test `test_unique_meme_id_spans_projects`, Task 4 Go test `TestUniqueMemeIDSpansProjects`.
3. **Starting a project twice / for a missing file / with a name whose slug exists.** The first two must raise `SystemExit` with a clear message and move nothing. The third must pick `-2`. → Task 2 tests.
4. **Board loads with a malformed `project.yaml`** (missing `recording`, recording file deleted). The board must still load. Skip that project and log it. Don't crash. → Task 4 test `TestBrokenProjectIsSkipped`.
5. **Recording in `recordings/clips/` (Replay Buffer) or legacy `videos/gta6/`, which may be a symlink to recordings.** `project new` must move the real file once, and Footage must not list it twice afterwards. → Task 2 test `test_create_from_clips_subfolder`, Task 4 test `TestProjectRecordingListedOnce`.

---

### Task 1: Python project model and path resolvers

**Files:**
- Create: `storypipe/projects.py`
- Modify: `storypipe/config.py:14-20` (add `cfg["projects_dir"] = ROOT / cfg.get("projects_dir", "content/gta/projects")` and `cfg["root"] = ROOT`)
- Modify: `config.yaml` (add `projects_dir: content/gta/projects` next to `cuts_dir`)
- Test: `tests/test_projects.py`

**Interfaces:**
- Produces (all take `cfg` with keys `root`, `projects_dir`, `work_dir`, `cuts_dir`, `memes_dir`; tests pass a dict of tmp paths):
  - `@dataclass Project: slug: str; name: str; recording: str; status: str; created: str; folder: Path` with property `video -> Path` (`folder / recording`)
  - `read(folder: Path) -> Project | None`. `None` if `project.yaml` is missing or has no `recording`.
  - `write(project: Project) -> None` writes `project.yaml` exactly per Global Constraints.
  - `load_all(cfg) -> list[Project]`, sorted by `created` descending, then slug.
  - `of_video(cfg, video) -> Project | None`. The project whose folder is the video's parent (resolve both).
  - `default_name(stem: str) -> str`, `slugify(name: str) -> str`
  - `scan_file(cfg, video) -> Path`, `signals_file(cfg, video) -> Path`, `sheets_dir(cfg, video) -> Path`, `find_file(cfg, video) -> Path`, `flags_file(cfg, video) -> Path`, `cuts_dir(cfg, video) -> Path`, `memes_dir(cfg, video) -> Path`. In a project: `scan/scan.json`, `scan/signals.npz`, `scan/`, `scan/find.json`, `flags.json`, `cuts/`, `memes/`. Outside: `work/scan/<stem>.json`, `work/scan/<stem>.npz`, `work/scan/<stem>/`, `work/find/<stem>.json`, `work/flags/<stem>.json`, `<cuts_dir>/<stem>/`, `cfg["memes_dir"]`.
  - `meme_files(cfg) -> list[Path]`: `memes_dir/*.md` + `projects_dir/*/memes/*.md`, sorted by name.
  - `meme_path(cfg, meme_id: str) -> Path | None`: legacy folder first, then projects in slug order.
  - `unique_meme_id(cfg, base: str) -> str`: `base`, `base-2`, … not taken anywhere.

- [ ] **Step 1: Write the failing tests** in `tests/test_projects.py` with a `cfg` fixture of tmp dirs:
  - `test_write_then_read_roundtrip`: write `Project("dec-22-02-08","Dec 22 02:08","a b.mov","active","2026-12-22",folder)` → `read(folder) == same`. Assert the file text is exactly `"name: Dec 22 02:08\nrecording: a b.mov\nstatus: active\ncreated: 2026-12-22\n"`.
  - `test_read_without_recording_is_none`
  - `test_default_name`: `"2026-12-22 02-08-41"` → `"Dec 22 02:08"`, `"impound"` → `"impound"`.
  - `test_resolvers_inside_project`: `scan_file` → `folder/"scan"/"scan.json"`, and so on for all seven.
  - `test_resolvers_outside_project`: legacy paths as listed above.
  - `test_meme_files_and_path_span_projects`
  - `test_unique_meme_id_spans_projects`: `x.md` in legacy, `x-2.md` in a project → `unique_meme_id(cfg,"x") == "x-3"`.
- [ ] **Step 2:** `.venv/bin/python -m pytest -q tests/test_projects.py` → FAIL (`ModuleNotFoundError: storypipe.projects`).
- [ ] **Step 3:** Implement `storypipe/projects.py` and the config keys. Parse `project.yaml` with the same `key: value` split as `meme.parse`. No YAML library.
- [ ] **Step 4:** Tests pass. Run the full Python suite too.
- [ ] **Step 5:** Commit `Projects: folder model and path resolvers`.

### Task 2: Start, migrate, rename, archive (Python) + CLI

**Files:**
- Modify: `storypipe/projects.py`
- Modify: `storypipe/cli.py` (add `"project"` to the command choices and dispatch it, plus the usage lines at the top)
- Modify: `.gitignore` (ignore `content/gta/projects/*/*.mov`, `*.mkv`, `*.mp4`, `content/gta/projects/*/scan/`, `content/gta/projects/*/cuts/`)
- Test: `tests/test_projects.py`

**Interfaces:**
- Consumes: Task 1.
- Produces:
  - `create(cfg, recording: Path, name: str | None = None, *, dry_run=False) -> Project`. Order: validate (file exists, not already in a project, else `SystemExit`). Pick the slug. `mkdir`. Move the recording (`Path.rename`, resolving symlinks so the real file moves). Write `project.yaml`. Move the legacy `work/scan/<stem>.json` → `scan/scan.json`, `work/scan/<stem>.npz` → `scan/signals.npz`, the `work/scan/<stem>/` contents → `scan/`, `work/find/<stem>.json` → `scan/find.json`, `work/flags/<stem>.json` → `flags.json`, and `<cuts_dir>/<stem>/` contents → `cuts/`. Move every `meme_files` entry whose `clip:` resolves to the old recording into `memes/`, rewriting that line to the new root-relative path. Rewrite absolute `sheet` paths inside `scan.json` and `find.json` that pointed into `work/scan/<stem>/` so they point into `scan/`. `dry_run` prints each move as `move <src> -> <dst>` and changes nothing.
  - `migrate(cfg, *, dry_run=False) -> list[Project]`: `create` for each recording under `content/gta/recordings/`, `recordings/clips/` and `videos/*/` that has at least one of: a meme, a scan, flags, a find, cuts.
  - `rename(cfg, slug, name) -> Project`, `set_status(cfg, slug, status) -> Project` (`status` must be `active` or `archived`).
  - CLI: `project new <recording> [--name N]`, `project list`, `project rename <slug> <name>`, `project archive <slug>`, `project unarchive <slug>`, `project migrate [--dry-run]`. `project list` prints `slug<TAB>status<TAB>name<TAB>recording`.

- [ ] **Step 1: Write failing tests:**
  - `test_create_moves_recording_and_writes_yaml`
  - `test_create_moves_memes_and_rewrites_clip`: a meme with `clip: content/gta/recordings/r.mov` ends in `projects/<slug>/memes/` with `clip: content/gta/projects/<slug>/r.mov`. A meme for a different recording stays put.
  - `test_create_moves_scan_flags_find_cuts`, and checks that `scan.json` moment `sheet` paths now point into `scan/`.
  - `test_create_twice_raises_and_moves_nothing`, `test_create_missing_file_raises`
  - `test_slug_collision_numbers`
  - `test_create_from_clips_subfolder`, plus the symlinked `videos/gta6` case (the real file moves once).
  - `test_dry_run_changes_nothing`
  - `test_migrate_only_recordings_with_work`
  - `test_rename_keeps_slug`, `test_set_status_rejects_unknown`
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement. Use `shutil.move` for directories.
- [ ] **Step 4:** Tests pass (full suite).
- [ ] **Step 5:** Commit `Projects: start, migrate, rename and archive`.

### Task 3: Python callers use the resolvers

**Files (modify):** `storypipe/scan.py:28-35, 214, 289-367` (`scan_path` and `signals_path` delegate to `projects.scan_file` / `projects.signals_file`; sheets go to `projects.sheets_dir`; cuts go to `projects.cuts_dir`; peek writes into `projects.sheets_dir(...)/"peek"`), `storypipe/cli.py:248` (peek dest), `storypipe/flags.py:11`, `storypipe/find_clips.py:88-89`, `storypipe/agent.py` (lines 48-49 and 427: the prompt names `{memes_dir}` = `projects.memes_dir(cfg, video)` relative to root. Lines 132-137, 207, 223, 387 and 485 use the resolvers. Line 500: accept any path in `projects.meme_files(cfg)`), `storypipe/scout.py:59,73`, `storypipe/meme.py:772-776` (`projects.meme_files`), `storypipe/stats.py:191`, `storypipe/publish.py:87-90` and `storypipe/db.py:171` (`projects.meme_path(cfg, id) is not None`).
**Test:** extend `tests/test_projects.py`. Update existing tests that hard-code `work/scan/<stem>` only where they now build a project.

**Interfaces:** Consumes Task 1. Produces nothing new. Existing function signatures stay.

- [ ] **Step 1: Write failing tests:**
  - `test_scan_paths_for_project_video`: `scan.scan_path(cfg, project.video) == folder/"scan"/"scan.json"`.
  - `test_flags_path_for_project_video`
  - `test_memes_render_list_includes_project_memes`: `meme.py`'s todo list contains a project meme.
  - `test_publish_account_for_project_meme_is_gta`
  - `test_automemes_prompt_names_project_memes_dir`: the formatted `MEMES_PROMPT` contains `content/gta/projects/<slug>/memes/`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Switch each caller listed above. Remove nothing else.
- [ ] **Step 4:** Full Python suite passes. Confirm no `work_dir"] / "scan"`, `/ "flags" /`, `/ "find" /` or `cfg["memes_dir"].glob` remain outside `projects.py` (`grep -rn` and paste the output).
- [ ] **Step 5:** Commit `Projects: scan, flags, find, cuts and memes follow the project folder`.

### Task 4: Go reads projects and the board shows them

**Files:**
- Create: `desk/projects.go`, `desk/projects_test.go`
- Modify: `desk/paths.go` (`projectsDir`), `desk/clips.go` (`flagsPath` at line 72 → `flagsFileFor`, line 83 find, line 129 `uniqueMemeID`, lines 272-279 `scanMemes` iterates `memeFiles`, lines 336-364 `scanFootage` also lists each project's recording, line 376 scan json, line 401 cuts), `desk/server.go:374` (board JSON gains `"projects"`), `desk/server.go:847` (new meme goes to `memesDirFor`), `desk/server.go:995` (cc cut dest), `desk/server.go:1350` (`/file/` allows `projectsDir+"/"` + video ext, `/scan/` images, and `/cuts/` videos)

**Interfaces:**
- Produces:
  - `type Project struct { Slug, Name, Recording, Status, Created, Folder string; Video string \`json:"video"\` /* root-relative */; Moments, Drafts, Rendered, Posted int }` with JSON tags `slug,name,recording,status,created,folder,video,moments,drafts,rendered,posted`
  - `readProject(root, folderRel string) (Project, bool)`, `scanProjects(root string, memes []Meme, footage []Footage) []Project`. Counts: `Moments` = that Footage's non-found moments. `Drafts` = memes with status `new` or `stale`. `Rendered`/`Posted` by status.
  - `projectOf(root, videoAbs string) *Project`
  - `scanFileFor`, `findFileFor`, `flagsFileFor`, `cutsDirFor`, `memesDirFor` (each `(root, videoAbs string) string`, with the same layout as Task 1)
  - `memeFiles(root string) []string` (abs paths), `memePath(root, id string) string` ("" if none)
  - `Footage.Project string \`json:"project"\`` and `Meme.Project string \`json:"project"\``, holding the slug or "".
- Consumes: Python `project.yaml` format (Task 1).

- [ ] **Step 1: Write failing tests** in `desk/projects_test.go`:
  - `TestPythonProjectYamlReadByGo`: run `.venv/bin/python -c` with `storypipe.projects.write` into a temp folder (skip if no venv, as in `TestPythonRubricReviewAppearsInFootage`), then `readProject` matches every field.
  - `TestResolversInsideAndOutsideProject`
  - `TestBoardListsProjectsWithCounts`: a temp root with one project, two memes (one rendered) → `scanProjects` counts.
  - `TestBrokenProjectIsSkipped`, `TestProjectRecordingListedOnce`, `TestUniqueMemeIDSpansProjects`
  - `TestFileAllowsProjectMedia`: `/file/content/gta/projects/x/r.mov` and `/scan/m01.jpg` serve. `/file/content/gta/projects/x/project.yaml` is 404.
  - Extend `TestPathsMatchConfig` for `projects_dir`.
- [ ] **Step 2:** `cd desk && go test ./...` → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Go and Python suites pass.
- [ ] **Step 5:** Commit `Storydesk: read projects and serve their files`.

### Task 5: Storydesk actions for projects

**Files:** Modify `desk/server.go` (`act` switch near lines 1011-1062). Test: `desk/server_test.go`.

**Interfaces:**
- Consumes: Task 2 CLI, Task 4 `projectOf`.
- Produces actions on `/api/act`: `{"do":"project-new","file":<root-rel recording>,"text":<optional name>}`, `{"do":"project-rename","key":<slug>,"text":<name>}`, `{"do":"project-archive","key":<slug>}`, `{"do":"project-unarchive","key":<slug>}`. Each runs `.venv/bin/python -m storypipe project …` synchronously and returns its stdout's last line as `message` (or the error as 409). `project-new` refuses while a scan, automemes or cuts job is running on that file.
- `scan`, `cuts`, `automemes`, `cuts-flags`, `automemes-flags`, `find-clips`, `find`: return error `Start a project for this recording first` when `projectOf` is nil.

- [ ] **Step 1: Write failing tests** with the existing `fakePipeline` helper: `TestProjectNewRunsPython` (the fake python logs argv: `-m storypipe project new <file> --name <text>`), `TestScanOutsideProjectRefused`, `TestScanInsideProjectStarts`.
- [ ] **Step 2:** Run → FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Both suites pass.
- [ ] **Step 5:** Commit `Storydesk: start, rename and archive projects; scan only inside one`.

### Task 6: Clips home and project view (UI)

**Files:** Modify `desk/ui/app.js` (around lines 174-179, 250-252, 330, 380-400, 443-460), `desk/ui/app.css`, `desk/ui/index.html` if a container is needed.

**Interfaces:** Consumes board JSON `projects`, `footage[].project`, `memes[].project` and the Task 5 actions.

Behavior (match the mockup):
- `S.project` (slug or null), remembered in `localStorage` inside try/catch.
- **Home** (`S.project == null`): left column **NEW FOOTAGE · n** lists footage with `project === ""`, each with a `+ PROJECT` button (`prompt()` for an optional name → `project-new`). There is no scan button there. The right side has a **Projects** grid of cards: stage label, duration, name, recording file, and MOMENTS / DRAFTS / RENDERED / POSTED counts. Filter buttons **ACTIVE n** / **ARCHIVED n**. Clicking a card sets `S.project`. Legacy memes with no project show as one extra card, **Unsorted**, when any exist.
- Stage label, first match wins: `DRAFTING` (drafts > 0), `POSTING` (rendered > 0 and posted > 0), `READY TO POST` (rendered > 0), `DONE` (posted > 0), then `SCANNED` / `NOT SCANNED`.
- **Project view**: breadcrumb `CLIPS / <NAME>` (CLIPS returns home), the name (click to rename), and archive/unarchive. The existing `CLIP_COLS` board is filtered to that project's footage card and memes. The footage card opens the existing footage panel unchanged (flags, timeline, scan, AI: Find Clips).
- Readout stats (line 250) count only what is shown.

- [ ] **Step 1:** Implement. Rebuild: `cd desk && go install -ldflags "-X main.defaultRoot=$(cd .. && pwd)" . && macos/build.sh`.
- [ ] **Step 2:** Run the app against a temp copy or after Task 7's dry run. Take the verifier's marked-up screenshots of home and of one project (AGENTS.md UI rule) and attach them to the PR.
- [ ] **Step 3:** Both suites pass.
- [ ] **Step 4:** Commit `Storydesk: Clips home with projects and a per-project view`.

### Task 7: Docs and migration of the real data

**Files:** Modify `AGENTS.md` (GTA 6 clips steps 1, 4 and 6, Hand flags, Storydesk Clips, the Commands list `project …`, and the Layout line), `docs/guides/SCORING.md` / `CAPTIONS.md` only if they name `content/gta/memes/` paths.

- [ ] **Step 1:** Update the docs. New workflow step 1: `project new <recording>` then `scan content/gta/projects/<slug>/<file>`. Memes path: `content/gta/projects/<slug>/memes/<short-name>.md`.
- [ ] **Step 2:** `.venv/bin/python -m storypipe project migrate --dry-run`. Paste the output into the PR. Expected: projects for `2026-11-19 23-54-41`, `2026-11-29 03-09-54`, `2026-12-03 01-14-12`, `2026-12-13 00-14-00`. The `impound-attempts` meme stays in `content/gta/memes/`. The eight new Dec 21/22 recordings stay in New footage.
- [ ] **Step 3: STOP and ask the user before the real migration.** It moves their recordings. After they approve: `project migrate`, then `memes` (must render nothing new: every moved meme is already rendered or posted) and open Storydesk to confirm 42 memes still appear.
- [ ] **Step 4:** Commit the docs and the moved `memes/` files (tracked) as `Move existing clips into project folders`.

## Not covered by tests

- The real migration of the user's 10 recordings (manual, Task 7).
- Moving files across filesystems (`rename` fails across volumes; `shutil.move` copies). Fine for the external drive case but slow.
- UI behavior beyond the screenshots.
