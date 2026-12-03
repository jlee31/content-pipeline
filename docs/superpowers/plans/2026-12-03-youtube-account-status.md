# YouTube Account Status Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Let Storydesk check and refresh YouTube credentials and launch sign-in for Stories, GTA, and LeetCode accounts.

**Architecture:** A Go API action will call a small Python CLI command that inspects the selected account token, refreshes it when possible, and reports safe status data. A top-bar account panel will display status and start per-account sign-in through the existing OAuth flow.

**Tech Stack:** Go server, Python Storypipe OAuth client, embedded HTML/CSS/JavaScript.

**Spec:** `docs/superpowers/specs/2026-12-03-youtube-account-status.md`

## Global Constraints

- Reuse the existing Google OAuth client secret and `work/youtube_token_<account>.json` files.
- Account names and token scopes stay aligned with `storypipe.publish`.
- Refresh only occurs when the user asks the app to check status or when sign-in begins.
- Google account selection and consent remain in the browser.
- Never expose token contents in API responses, UI, or logs.

## Review Focus

- Missing client secret or token returns actionable status, without exposing credentials.
- Expired tokens with a valid refresh token are refreshed and persisted.
- Revoked refresh tokens report sign-in required.
- OAuth browser flow failure is shown against the selected account.
- All three account names are validated against the fixed supported set.

---

### Task 1: Token status and refresh command

**Files:**
- Modify `storypipe/publish.py`
- Modify `storypipe/cli.py`
- Test `tests/test_publish.py`

**Interfaces:**
- Produce `youtube_account_status(cfg, account) -> dict` with only `account`, `status`, and safe `message` fields.
- Produce CLI command `youtube-status <stories|gta|lc>` emitting JSON for the server.
- Reuse `youtube_client` credential loading and refresh behavior.

- [ ] Add tests for missing, valid, refreshed, and revoked credentials.
- [ ] Add command validation and JSON status output.
- [ ] Run focused Python tests.

### Task 2: Storydesk API and top-bar panel

**Files:**
- Modify `desk/server.go`
- Modify `desk/ui/index.html`
- Modify `desk/ui/app.js`
- Modify `desk/ui/app.css`
- Test `desk/server_test.go`

**Interfaces:**
- Add API actions `youtube-status` and `youtube-login`, keyed by supported account.
- Status action starts a Storypipe job that checks/refreshes the token.
- Login action starts the existing `youtube-auth <account>` flow as a job.
- Add a header control opening a panel with one status row and Check / Sign In controls per account.

- [ ] Add server action validation and focused Go tests.
- [ ] Add the account panel and status rendering.
- [ ] Run Python and Go test suites.

### Task 3: Install updated Storydesk

**Files:**
- Build `/Users/josephlee/Applications/Storydesk.app`

- [ ] Build and install the app.
- [ ] Confirm the app server reports all three account rows and controls render.

