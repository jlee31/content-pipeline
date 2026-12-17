# Inference Layer Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Measure the clip reviewer against hand labels, then give each automemes step its own model, one retry policy, and parallel review batches.

**Architecture:** `storypipe/llm.py` gains step-aware routing and a `parse=` retry in `ask()`. `storypipe/clip_review.py` gains a reusable `score_batch()` and a thread pool. A new `storypipe/evals.py` labels moments and scores any route against the labels.

**Tech Stack:** Python 3 stdlib (`concurrent.futures`, `contextvars`), pytest, existing `claude -p` / `codex exec` CLIs.

**Spec:** `docs/superpowers/specs/2026-12-17-inference-layer-design.md`

## Global Constraints

- Run `.venv/bin/pytest -q` and `cd desk && go test ./...` and paste the real output (AGENTS.md "Definition of done").
- Before saying done, break one line each feature depends on, confirm a test goes red, then revert.
- Step names exactly: `automemes.review`, `automemes.flag`, `automemes.locate`, `automemes.cut`, `automemes.captions`.
- Config keys exactly: `agents.models.<provider>.<step>`, `agents.parallel` (default 3).
- An explicit `provider:model` (from `--llm` or `work/llm.txt`) always beats `agents.models`.
- The usage-limit fallback to OpenRouter stays as it is: one retry, vision model when images are attached.
- Small focused commits, one per task at least.
- Nothing new under work/ is read by Go, so no Go reader test is needed. Confirm this still holds before finishing.

## Review Focus

1. **Worker threads lose `usage.attribute_to`.** ContextVars don't carry into `ThreadPoolExecutor` workers, so ledger rows would silently say `automemes.review` instead of `automemes-scout`. Test in Task 3.
2. **Two threads append to `usage.jsonl` at once.** Interleaved lines corrupt the ledger and break `usage`. Test in Task 3.
3. **A single batch fails partway.** Other batches' scores must still be saved, so the next run skips them, and the run then exits with that batch's peaks. Test in Task 3.
4. **`work/llm.txt` says `codex:gpt-5` while `agents.models.codex` names something else.** The switch's model must win. Test in Task 1.
5. **The eval runs with fewer than 20 labels, or a label's sheet is missing.** It should stop with a one-line message, not print meaningless precision. Test in Task 4.

---

### Task 0: Land the in-progress edits

The working tree has uncommitted `vision_route`, review fingerprint and scout `floor` changes. This plan builds on them.

- [ ] **Step 1:** Run `.venv/bin/pytest -q` and `cd desk && go test ./...`. Expected: the 2 known pre-existing failures at most.
- [ ] **Step 2:** Commit them in two commits: `llm: route default image calls to the OpenRouter vision model` (llm.py, find_clips.py, clip_review.py, test_llm.py, test_clip_review.py) and `scout: honour --min-score and stamp score` (agent.py, scout.py, test_scout.py, test_automemes.py). Ask the user first whether `desk/server_test.go` is theirs before committing it.

### Task 1: Step names and per-step models

**Files:**
- Modify: `storypipe/llm.py` (`choice`, `vision_route`), `storypipe/usage.py` (`record`, `summary`), `storypipe/cli.py` (`usage` printout)
- Modify callers: `storypipe/clip_review.py:181` → `automemes.review`; `storypipe/flag_window.py:51` → `automemes.flag`; `storypipe/scout.py:126` → `automemes.locate`, `:220` → `automemes.cut`, `:317` → `automemes.captions`
- Modify: `config.yaml` (commented `models:` example under `agents:`)
- Test: `tests/test_llm.py`, `tests/test_usage.py` (create if missing)

**Interfaces:**
- Produces: `llm.parent(task: str) -> str` (`"automemes.cut"` → `"automemes"`); `choice(cfg, task, override)` unchanged signature, now step-aware; ledger rows gain `step`; `usage.summary(cfg, days) -> list[dict]` rows keyed by `task`, `step`, with `seconds` added.

- [ ] **Step 1: Write failing tests** in `tests/test_llm.py`:

```python
CFG = {"agents": {"automemes": "claude", "models": {"claude": {"automemes.locate": "claude-haiku-5-5"},
                                                     "codex": {"automemes.locate": "gpt-5-mini"}}}}

def test_step_uses_parent_provider_and_its_own_model(monkeypatch):
    monkeypatch.setattr(llm, "switch", lambda cfg: None)
    assert llm.choice(CFG, "automemes.locate") == ("claude", "claude-haiku-5-5")
    assert llm.choice(CFG, "automemes.cut") == ("claude", None)

def test_switch_model_beats_per_step_model(monkeypatch):
    monkeypatch.setattr(llm, "switch", lambda cfg: "codex:gpt-5")
    assert llm.choice(CFG, "automemes.locate") == ("codex", "gpt-5")

def test_bare_switch_provider_still_gets_per_step_model(monkeypatch):
    monkeypatch.setattr(llm, "switch", lambda cfg: "codex")
    assert llm.choice(CFG, "automemes.locate") == ("codex", "gpt-5-mini")
```

  And in `tests/test_usage.py`: `record(cfg, "automemes.cut", ...)` inside `attribute_to("automemes-scout")` writes `task == "automemes-scout"` and `step == "automemes.cut"`. `summary` returns one row per (task, step) with `seconds` summed.

- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_llm.py tests/test_usage.py`. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - In `choice`, look up the provider via `a.get(task) or a.get(parent(task))`.
  - If no explicit model came from the override, switch or task entry, use `a["models"][provider][task]`.
  - Provider defaults (`agents.codex.model`, `agents.openrouter.model`) and the legacy per-task model apply only after that.
  - The legacy `cfg[task]["model"]` lookup uses `parent(task)`.
  - `vision_route` keeps comparing against the OpenRouter text default.
- [ ] **Step 4:** Update the 5 call sites and the cli `usage` table: columns TASK, STEP, CALLS, SECONDS, INPUT, CACHED, OUTPUT, COST USD.
- [ ] **Step 5:** Run `.venv/bin/pytest -q`. Expected: PASS, apart from the known pre-existing failures. Fix existing tests that assert `"automemes"` as the ledger task for these calls.
- [ ] **Step 6:** Commit `llm: name automemes steps and allow a model per step`.

### Task 2: One retry policy in `llm.ask`

**Files:**
- Modify: `storypipe/llm.py` (`ask`)
- Migrate: `storypipe/clip_review.py` review loop, `storypipe/scout.py` `locate` and `select_cut`, `storypipe/flag_window.py` reply parsing
- Leave alone: `scout.captions` (its "no caption qualified" verdict must not retry)
- Test: `tests/test_llm.py`, existing `tests/test_clip_review.py`, `tests/test_scout.py`, `tests/test_flags.py`

**Interfaces:**
- Consumes: step names from Task 1.
- Produces: `llm.ask(cfg, task, prompt, images=(), use=None, *, timeout=900, parse=None)`. With `parse`, it returns `parse(reply)`. A `ValueError`/`KeyError`/`TypeError` from `parse` retries once with this text appended: `"\n\nYour last reply was rejected: {exc}. Reply again in exactly the requested format."` A second failure re-raises the parse error. `subprocess.TimeoutExpired` retries once, then raises `SystemExit(f"{provider} timed out twice after {timeout}s")`. Without `parse`, behaviour is unchanged apart from the timeout retry.

- [ ] **Step 1: Write failing tests** (monkeypatch `llm._ask` with a list of replies or exceptions):
  - `test_ask_parse_retries_once_with_the_error`: replies `["nope", "[1]"]`, `parse=json.loads` → returns `[1]`, and the second prompt contains `"Your last reply was rejected"`.
  - `test_ask_parse_gives_up_after_one_retry`: two bad replies → `pytest.raises(json.JSONDecodeError)`, and `_ask` was called exactly 2 times.
  - `test_ask_retries_a_timeout_once`: `[TimeoutExpired, "ok"]` → `"ok"`. Two timeouts → `SystemExit` whose message contains `"timed out twice"`.
  - `test_usage_limit_fallback_still_happens_once_with_parse`: the first `_ask` raises `SystemExit("usage limit reached")` → the retry goes to an `openrouter:` route.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.** Order: timeout and parse retries wrap each provider attempt, and the usage-limit fallback wraps both. The worst case is 2 attempts × 2 providers.
- [ ] **Step 4: Migrate the callers.**
  - `clip_review` passes `parse=lambda t: grade(batch, loads_review(t))` and turns the final error into the existing `SystemExit("Incomplete rubric review of peaks …")`.
  - `select_cut` moves its validation into a `parse` closure.
  - `locate` and `flag_window` pass their JSON checks as `parse`.
  - Delete the old hand-written loops.
- [ ] **Step 5:** Run `.venv/bin/pytest -q`. Expected: PASS. `test_review_retries_once_when_a_peak_is_missing` must still pass unchanged.
- [ ] **Step 6:** Commit `llm: one format and timeout retry inside ask`.

### Task 3: Parallel review batches

**Files:**
- Modify: `storypipe/clip_review.py` (`review`; extract `score_batch`), `storypipe/usage.py` (lock in `record`)
- Test: `tests/test_clip_review.py`, `tests/test_usage.py`

**Interfaces:**
- Consumes: `llm.ask(..., parse=)` from Task 2.
- Produces: `clip_review.score_batch(cfg, batch: list[dict], guide: str, use: str | None) -> list[dict]`, which formats `REVIEW_PROMPT`, calls `llm.ask(cfg, "automemes.review", …, parse=…)`, and returns graded rows. Task 4 reuses it. Plus `clip_review.workers(cfg) -> int` = `int(cfg["agents"].get("parallel", 3))`, minimum 1.

- [ ] **Step 1: Write failing tests:**
  - `test_review_runs_batches_concurrently`: 24 pending candidates and `parallel: 3`. Fake `score_batch` blocks on a `threading.Barrier(3, timeout=2)`, then grades. Passes only if 3 run at once.
  - `test_failed_batch_keeps_finished_scores`: 3 batches, the middle raises `SystemExit`. Afterwards the scan JSON's `rubric_reviews` holds the other two batches' peaks, and `review` raises `SystemExit` naming the failed peaks.
  - `test_worker_rows_keep_the_attributed_task`: inside `usage.attribute_to("automemes-scout")`, `review` records ledger rows with `task == "automemes-scout"`.
  - `test_concurrent_record_lines_stay_whole` (test_usage.py): 8 threads × 50 `record` calls → 400 lines, each valid JSON.
- [ ] **Step 2:** Run them. Expected: FAIL.
- [ ] **Step 3: Implement.**
  - Use `ThreadPoolExecutor(workers(cfg))`. Submit each batch as `contextvars.copy_context().run(score_batch, …)`, and collect results with `as_completed`.
  - Call `save_review` on the main thread after each finished batch.
  - On the first failure, let in-flight batches finish and save them, then raise.
  - Keep the progress line, printing it when a batch finishes.
  - `usage.record` writes under a module `threading.Lock`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: PASS.
- [ ] **Step 5:** Add `parallel: 3` with a one-line comment under `agents:` in `config.yaml`, then commit `clip_review: score sheet batches in parallel`.

### Task 4: Labeled clip set and `eval`

**Files:**
- Create: `storypipe/evals.py`, `evals/clips.json` (starts as `[]`), `evals/sheets/.gitkeep`
- Modify: `storypipe/cli.py` (commands `eval-label`, `eval`; add both to the `db.check_files` skip list), `.gitignore` (`!evals/sheets/*.jpg`), `AGENTS.md` Commands (two lines)
- Test: `tests/test_evals.py`

**Interfaces:**
- Consumes: `clip_review.score_batch` (Task 3), `usage.attribute_to`, step names.
- Produces:
  - `evals.load(root: Path) -> list[dict]`: rows `{id, source, peak, start, end, sheet, keep: bool, note}`, with `sheet` relative to the repo.
  - `evals.label(cfg, video: Path, ask=input, show=open_sheet) -> int`: walks the recording's `rubric_reviews` that aren't labeled yet, highest score first. It shows each sheet and reads `k` / `s` / `n <note>` / `q`. Each kept or skipped moment's sheet is copied to `evals/sheets/<id>.jpg` and its row appended. The return value is the number of new labels.
  - `id` = `f"{video.stem}-{peak}"`.
  - `evals.score(rows: list[dict], verdicts: dict[str, int], floor: int) -> dict` returns `precision`, `recall`, `agreement`, `kept`, and `labels` (pure; no LLM).
  - `evals.run(cfg, use=None) -> dict` scores every row via `score_batch` in batches of 8 under `attribute_to("eval")`. It adds `seconds` and `tokens` (summed from ledger rows written during the run) and `route` (`llm.label(cfg, "automemes.review", use)`), and writes `work/evals/<UTC %Y%m%dT%H%M%S>.json`.
- CLI: `eval-label <recording>`, and `eval [--llm X]`, which prints one table row per metric next to the previous run for the same route, if any.

- [ ] **Step 1: Write failing tests:**
  - `test_score_counts_against_the_floor`: 4 rows (keep T,T,F,F) and verdicts 80, 50, 75, 10 at floor 70 → `precision == 0.5`, `recall == 0.5`, `agreement == 0.5`, `kept == 2`.
  - `test_label_copies_sheet_and_appends_row`: fake `ask` returns `"k"`, then `"n police spin"`, `"s"`, then `"q"`. Two rows are written: the first has `keep=True`, the second has `keep=False` and `note="police spin"`. The sheets exist under `evals/sheets/`. A rerun on the same recording skips both.
  - `test_run_refuses_under_20_labels`: 19 rows → `SystemExit` matching `"at least 20"`.
  - `test_run_refuses_missing_sheet`: 20 rows, one sheet absent → `SystemExit` naming that id.
  - `test_run_writes_result_with_route_and_tokens`: fake `score_batch` returns scores, and a fake `usage.record` call writes ledger rows. The result JSON has the `route`, `tokens` and `precision` keys.
  - Point `ROOT`/the evals dir at `tmp_path` with monkeypatch.
- [ ] **Step 2:** Run `.venv/bin/pytest -q tests/test_evals.py`. Expected: FAIL.
- [ ] **Step 3: Implement** `storypipe/evals.py` to the interfaces above. `open_sheet` = `subprocess.run(["open", path])`.
- [ ] **Step 4:** Run `.venv/bin/pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `evals: label clip moments and score the reviewer against them`.

### Task 5: Label, measure, decide (user + agent, no new code)

- [ ] **Step 1 (user):** Run `.venv/bin/python -m storypipe eval-label <recording>` on 3 or 4 scanned recordings until `evals/clips.json` has ≥ 40 rows and ≥ 10 keeps. Commit `evals: first 40 labels`.
- [ ] **Step 2:** Run `eval` with the default route, then `eval --llm claude:claude-sonnet-5-5` and `eval --llm claude:claude-haiku-5-5`. Report the precision, recall, seconds and tokens for each in a 3-row table.
- [ ] **Step 3:** For each step where the cheaper model is within 5 points of precision and recall, set it under `agents.models.claude` in `config.yaml`. Commit `config: cheaper models for <steps>`.
- [ ] **Step 4 (user):** Render 5 clips from one recording with `--mode legacy` and 5 with `--mode scout`, then judge them in Storydesk's blind comparison. Set `agents.automemes_mode` to the winner and commit `config: automemes_mode <winner>`.
- [ ] **Step 5:** Run `usage --days 7` and paste it. That's the before/after baseline for any later move to the direct API.
