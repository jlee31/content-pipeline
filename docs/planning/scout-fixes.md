# Scout loop: review fixes

Context: `docs/superpowers/plans/2026-12-10-clip-scout-loop.md` is implemented (uncommitted) in `storypipe/scout.py`,
`storypipe/usage.py`, `storypipe/llm.py`, `storypipe/agent.py`, `storypipe/flag_window.py`, `storypipe/clip_review.py`.
Fix the issues below. For each: write a failing test first, fix, run `.venv/bin/python -m pytest -q tests`.
Keep the plan's interfaces and the Global Constraints. Don't change the `automemes_mode: legacy` default.

## Must fix

1. **Long-form can't happen** (`scout.select_cut`). The long window is clipped to the keeper window (~30 s), so a
   30-60 s cut can only be the whole window. Per the plan: when `stages >= 2`, widen to up to 60 s around the
   payoff, clamped to `[0, recording duration]` (not to the keeper window). Short-form near a keeper edge shrinks the
   window to ~8 s, which forces a single exact cut: also clamp short-form `[payoff-14, payoff+6]` to the recording, not
   the keeper. Tests: a stages=3 keeper with a 30 s window accepts a 45 s cut. A payoff 2 s after the keeper start
   still gets a window of 20 s or more.

2. **The motion gate is too strict** (`scout.motion_check` / `validate_cut`). Below-median motion at the start sample rejects
   about half of all starts. Replace it with: reject only when the mean motion over `[start, start+1]` (average the per-second
   samples it covers, not a single interpolated value) is below 25% of the recording's median motion, i.e. a dead
   first second. Tests: a brief still moment (motion 0.5x median) passes. Zero motion fails. No signals file skips the rule.

3. **A flag loses to a nearby scan moment** (`scout.keepers`). A point flag within 3 s of a scan moment uses the scan's
   start/end instead of `flag_window.resolve`. AGENTS.md says flags beat scan moments: always use the flag's resolved
   window. Keep the matched moment's `clip_reason` as context. Test: flag t=300 that resolves to 255-285 next to a scan
   moment 281-311 gives a keeper of 255-285.

4. **One error aborts the whole run instead of skipping a keeper.**
   - `captions()`: a missing `**Captions:**` heading in AGENTS.md (IndexError) should become a clear `ValueError`.
   - `examples()`: any `sqlite3.Error` or KeyError from `stats.report` should give `[]`.
   - `flag_window.resolve`: a JSON reply that isn't an object (a list or a number) should raise `ValueError`, not AttributeError.
   - `scout.run`: the safety net per keeper should catch `Exception` (not BaseException), turn it into
     `("SKIPPED", "<peak>: <ExcType>: <msg>")` and continue.
   Tests for each.

5. **Scout usage isn't separable** (`usage`). Wrap the scout path in `agent.memes` (or `scout.run`/`drafts`) in
   `usage.attribute_to("automemes-scout")`, so `usage` shows `automemes-legacy` and `automemes-scout` side by side.
   Test: a scout run with a faked `llm.ask` logs rows under `automemes-scout`.

## Should fix

6. **Judge "none qualify"** (`scout.captions` → `winners`). `{"best": null}` is a valid verdict. Raise
   `ValueError("no caption qualified: <why>")` without spending the retry, so the keeper is SKIPPED with that reason.

7. **`llm.claude_reply` crashes on unexpected output.** Non-JSON stdout, or JSON without `result` (e.g.
   `"subtype": "error_max_turns"`), should give `SystemExit("Claude returned no result (<subtype or 'not JSON'>); see <log>")`
   in `llm.ask` and in legacy `agent.memes`. Usage is still recorded when present. Tests for both cases.

8. **Legacy codex results and transcript** (`agent.memes`, legacy). Parse `RESULT:`/`SKIPPED:` lines from the
   last message **and** from every `agent_message` item in the JSONL, deduplicated in order. Also write a readable
   transcript (the agent_message texts and command executions) to `work/agent/memes-<stem>.log`, and keep the raw
   JSONL in `memes-<stem>.jsonl`. Test: a RESULT line in an earlier agent_message is still returned.

9. **Repeated work.** Compute `examples(cfg)` and `sounds()` once per `run()`/`drafts()` and pass them down. Don't call
   `stats.report` or glob the sounds folder per keeper.

## Done when

- `.venv/bin/python -m pytest -q tests` passes and `cd desk && go test ./...` passes.
- Do not commit. The implementation itself is still uncommitted, and the user will review and commit everything.
- Reply with a list: item number and one line on what changed. Flag any item you didn't do, and why.
