# Instagram publishing + TikTok direct-post rework

**Date:** 2026-12-12
**Status:** approved design, pre-implementation
**Scope:** add Instagram Reels publishing as a third platform in `storypipe/publish.py`, mirroring
the existing YouTube/TikTok flow; rework the TikTok path so it can actually post publicly instead of
dropping expiring inbox notifications.

## Goal

`upload <id ...>` already posts `output/review/<id>.mp4` to YouTube and TikTok and marks it posted.
After this change it also posts to Instagram (`--ig`), and TikTok posts straight to the account
(`direct` mode) instead of sending an inbox notification that expires unused.

The guiding principle is **mirror, don't abstract**: YouTube and TikTok are each "a function that
returns a result dict, looped over in `run()` and recorded via `db.record_upload`." Instagram becomes
a third such function. No new platform framework.

## Background / why

- Instagram has no upload API for personal accounts. The account `his_her_gta6` is being switched to a
  **professional (Creator)** account and published through **"Instagram API with Instagram Login"**
  (Meta app `content-pipeline`, App ID `1154881710764772`). This path needs **no Facebook Page**.
- Instagram's publish API does **not** accept a local file upload. You create a media container that
  references a **publicly reachable HTTPS video URL**, Meta fetches and transcodes it, then you publish
  the container. So the pipeline must briefly expose the local mp4 at a public URL at upload time. We do
  this with a short-lived **Cloudflare tunnel** (`cloudflared`), torn down immediately after.
- TikTok uploads currently use `mode: inbox`, which does not create a draft — it sends an expiring
  app notification. Those expire unused. The existing `direct` branch is incomplete: TikTok requires a
  `creator_info/query` call before a direct post, which the current code skips, so flipping to `direct`
  today would fail. This rework completes `direct` mode and targets public posting.

## Non-goals (v1)

- `schedule` (YouTube `publishAt`) stays **YouTube-only**. Instagram publishes immediately — no scheduled
  publish via API; TikTok likewise. `schedule.py` is untouched.
- Instagram / TikTok **analytics** in `stats.py` — out of scope. Dev-mode apps don't expose it cleanly.
- **No multi-account routing for Instagram.** YouTube routes leet->lc, meme->gta, else stories. Instagram
  is a single account (`his_her_gta6`), one token file. `upload --ig <id>` posts whatever id it's given.

## Components

### 1. `storypipe/tunnel.py` (new)

A context manager that exposes exactly one local file over a temporary public HTTPS URL.

```
@contextmanager
def public_url(path: Path) -> Iterator[str]:
    # 1. serve `path`'s parent (or a temp dir holding only `path`) via http.server on a random port
    # 2. subprocess cloudflared tunnel --url http://127.0.0.1:<port> --no-autoupdate
    # 3. parse the printed https://<rand>.trycloudflare.com URL from cloudflared stderr
    # 4. yield f"{tunnel_url}/{path.name}"
    # 5. finally: terminate cloudflared + shut down the http server
```

- Serve only the one file: use a temp dir containing a symlink/copy of `path`, or a request handler that
  404s everything except `path.name`. Avoid exposing the whole `review_dir`.
- `cloudflared` missing → raise `SystemExit("Instagram: cloudflared not found (brew install cloudflared)")`.
- Parse the tunnel URL with a timeout (~30s); raise a clear error if it never appears.
- Small unit test mocks `subprocess.Popen` and asserts the URL is parsed and the process is killed on exit.

### 2. Instagram in `storypipe/publish.py`

Config / constants:
- `DEFAULTS["instagram"] = {"share_to_feed": True}` (Reels also shown in the main grid).
- `IG_API = "https://graph.instagram.com/v22.0"`, `IG_SCOPES = "instagram_business_basic,instagram_business_content_publish"`.
- `.env`: `IG_APP_ID`, `IG_APP_SECRET`, `IG_REDIRECT_URI`. Default redirect `https://localhost/ig-callback`
  (paste-the-redirect-URL flow like TikTok; it only has to match the Meta app config). A hosted page such
  as `https://jlee31.github.io/content-pipeline/ig/` also works if preferred.

Auth (mirrors the TikTok auth shape):
- `instagram_env()` → (app_id, app_secret, redirect) or `SystemExit` with the setup hint.
- `instagram_auth(cfg)` — `webbrowser.open` the Instagram-Login consent URL; user pastes the redirect URL
  back; exchange `code` → short-lived token → **long-lived token (~60 days)**; fetch and store the
  `ig_user_id` (`GET /me?fields=user_id`). Save `{access_token, ig_user_id, expires_at}` to
  `work/instagram_token.json`. Reuse `code_from()` for the pasted redirect URL.
- `instagram_token(cfg)` → returns a valid token, refreshing via `GET /refresh_access_token?grant_type=ig_refresh_token`
  when near expiry (same pattern as `tiktok_token`). Returns `(token, ig_user_id)`.
- `instagram_account_status(cfg)` → `{status, message}` for storydesk: `signin` (no/unreadable token),
  `expired` (can't refresh), `connected`, `unknown` (network). Never leaks token contents. Mirrors
  `youtube_account_status`'s contract and its tests.

Upload:
```
def upload_instagram(cfg, item_id):
    token, ig_user_id = instagram_token(cfg)
    caption = _ig_caption(metadata(cfg, item_id))      # title + up to 30 hashtags, <=2200 chars
    video = cfg["review_dir"] / f"{item_id}.mp4"
    with tunnel.public_url(video) as url:
        creation_id = _ig_create_container(token, ig_user_id, url, caption)  # media_type=REELS, video_url
        _ig_wait_finished(creation_id, token)          # poll status_code until FINISHED (30-90s)
        media_id = _ig_publish(token, ig_user_id, creation_id)
    permalink = _ig_permalink(token, media_id)         # best-effort; fall back to media_id
    return {"id": media_id, "url": permalink, "status": "PUBLISH_COMPLETE"}
```
- Container creation: `POST /{ig_user_id}/media` with `media_type=REELS`, `video_url=url`,
  `caption`, `share_to_feed`.
- Status poll: `GET /{creation_id}?fields=status_code` until `FINISHED`; `ERROR`/`EXPIRED` → `SystemExit`
  with the status detail. Same poll-loop shape as `upload_tiktok` (bounded retries + sleep).
- Publish: `POST /{ig_user_id}/media_publish` with `creation_id`.
- Rate limit note: 100 API posts / 24h per account — surfaced via Meta's error if hit; `explain()` can map it.

### 3. `run()` + CLI generalize to three platforms

`storypipe/publish.py`:
- `run(cfg, ids, yt=True, tt=True, ig=True, publish_at=None, *, keep_review_until_both=False)`.
- Add instagram to the platform list:
  `(("youtube", yt, lambda: upload_youtube(...)), ("tiktok", tt, ...), ("instagram", ig, lambda: upload_instagram(cfg, item_id)))`.
- `required` set and the "mark posted once all selected platforms succeed" logic already generalize by
  iterating this list; `keep_review_until_both` keeps its meaning (keep review files until every
  *required* platform is done). Keyword name unchanged to avoid churn; it governs all selected platforms.

`storypipe/cli.py`:
- Add `--ig` ("upload: Instagram only"). Replace `both = args.yt == args.tt` with an N-platform rule:
  `flags = {"yt": args.yt, "tt": args.tt, "ig": args.ig}; none = not any(flags.values())`, then each
  platform runs if its flag is set or `none` (no flag → all three).
- Add commands `instagram-auth` and `instagram-status` (JSON, for storydesk), next to the YouTube/TikTok ones.

`db.record_upload` is already platform-generic (`platform` string) — passes `"instagram"`, no DB change.

### 4. TikTok direct-post rework (`storypipe/publish.py`)

- New `tiktok_creator_info(token)` → `POST /post/publish/creator_info/query/`; returns the allowed
  `privacy_level_options`, the creator's interaction toggles (`comment_disabled`, `duet_disabled`,
  `stitch_disabled`), and `max_video_post_duration_sec`.
- `upload_tiktok` `direct` branch:
  - call `creator_info` first;
  - read requested privacy from config (`tiktok.privacy`, default `PUBLIC_TO_EVERYONE`);
  - if the requested privacy is **not** in `privacy_level_options`, raise a clear `SystemExit`
    (e.g. "TikTok: app not audited yet — only SELF_ONLY allowed; set publish.tiktok.privacy: SELF_ONLY")
    instead of letting TikTok reject it opaquely;
  - honor the creator's interaction toggles when building `post_info` (don't enable duet/stitch/comment
    that the creator has disabled);
  - keep the existing FILE_UPLOAD + status-poll flow.
- `config.yaml`: `tiktok.mode: direct`, add `tiktok.privacy: PUBLIC_TO_EVERYONE`. Until the TikTok app
  passes audit, the user sets `SELF_ONLY` to post privately; flipping to public is then one config line.
- `inbox` mode stays supported in code (unchanged branch) as a fallback, just no longer the default.

### 5. storydesk (Go, `desk/`)

- `desk/ui/app.js` `postButtons` (~line 916): add `["instagram", "Instagram"]` so "Post on Instagram"
  shows on all three lists (stories, memes, leet).
- `desk/server.go` upload func (~line 505): add `case "instagram": args = append(args, "--ig")`.
- Account-status panel: add `instagram-status` alongside the YouTube status call (single account; no
  per-account loop). Minimal — reuse the existing status rendering.
- Rebuild note for the implementer: `desk/macos/build.sh` after Go/JS changes.

### 6. config.yaml

```yaml
publish:
  # ...existing youtube block...
  tiktok:
    mode: direct              # direct: posts to the account | inbox: expiring app notification (old default)
    privacy: PUBLIC_TO_EVERYONE   # unaudited apps: use SELF_ONLY (posts private; flip in-app)
  instagram:
    share_to_feed: true       # Reels also appear in the main profile grid
```

## Data flow (Instagram)

```
upload --ig <id>
  -> metadata(id) ................ caption (title + <=30 hashtags)
  -> instagram_token() ........... valid long-lived token + ig_user_id (refresh if near expiry)
  -> tunnel.public_url(mp4) ...... https://<rand>.trycloudflare.com/<id>.mp4   (torn down after)
  -> POST /media (REELS, video_url, caption) -> creation_id
  -> poll GET /<creation_id>?fields=status_code until FINISHED
  -> POST /media_publish (creation_id) -> media_id
  -> record_upload(id, "instagram", {id, url, status, at})
  -> mark_posted once all selected platforms done
```

## Error handling

- Each platform upload is independent in `run()`: a platform failure records nothing for it, keeps the
  review files, and a later `upload` retries only the missing platforms (existing behavior, now 3-way).
- `tunnel` failures (`cloudflared` missing, URL never appears) → `SystemExit` with a plain hint; the
  tunnel is always torn down in `finally`, even on failure mid-upload.
- IG container `ERROR`/`EXPIRED` status, or TikTok disallowed privacy → `SystemExit` with the specific
  reason. `explain()` gains IG/TikTok known-error mappings (rate limit, unaudited privacy) for plain text.
- Tokens: a missing/unreadable/expired-unrefreshable token → `SystemExit` telling the user to run
  `instagram-auth` / `tiktok-auth`. No token contents in any message or status dict.

## Testing (`tests/test_publish.py`, mirrors existing style — all HTTP mocked, no network)

- `run()` extended for the third platform: records instagram result, marks posted only when all selected
  platforms succeed, keeps review when one fails (parametrize the existing tests over the 3rd platform).
- `upload_instagram`: monkeypatch `tunnel.public_url` to yield a fake URL and `requests` to return
  canned container/status/publish responses; assert the returned dict and the call sequence.
- `instagram_account_status`: signin / expired / connected / network cases, asserting no token leakage
  (same shape as the YouTube status tests).
- `tiktok_creator_info` + privacy validation: requested privacy not in allowed options raises with a
  legible message; allowed privacy proceeds; interaction toggles are honored.
- `tests/test_tunnel.py` (new): mock `subprocess.Popen`, assert URL parsed and process terminated on exit.

## Docs

- `AGENTS.md` "Commands" + the publish/upload paragraph: document `--ig`, `instagram-auth`,
  `instagram-status`, the TikTok `direct` default, and the `cloudflared` dependency.
- `storypipe/publish.py` module docstring: add the Instagram setup lines (Meta app, Instagram-Login,
  tester, env vars, cloudflared) next to the existing YouTube/TikTok notes.
- `README.md`: Instagram one-time setup section mirroring the YouTube/TikTok ones.

## Open items (not blocking the build)

- Meta app `content-pipeline` (App ID `1154881710764772`) still needs: Instagram API with Instagram
  Login product added, the two permissions, the redirect URI, the IG account connected, and the user
  added+accepted as Instagram Tester. Code is built against the env vars; `instagram-auth` is run once
  those are done.
- `cloudflared` is not installed on the machine yet (`brew install cloudflared`). The tunnel raises a
  clear error until it is.
- Brand note: `his_her_gta6` reads as a GTA-clips handle, but the button shows on all three lists per the
  user's "post all storydesk videos" request. Easy to restrict later if Reddit-story posts feel off-brand.
