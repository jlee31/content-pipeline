# YouTube account status and sign-in

## Intent
Give Storydesk one place to see whether the Stories, GTA, and LeetCode YouTube accounts can currently authenticate, and launch Google sign-in when an account needs attention.

## Scope
- Add a YouTube accounts panel reachable from the existing top bar.
- Show each account as connected, expired, needs sign-in, or unable to verify.
- A user-triggered check refreshes an expired access token using its refresh token and saves the refreshed credentials.
- Add a per-account sign-in action that launches the existing installed-app OAuth flow and saves the new token.
- Report errors next to the affected account without exposing token contents.

## Approaches
- Top-bar account panel, chosen. One place to inspect all supported accounts and reauthorize the one needing attention.
- Upload-screen controls. Status would be fragmented across publishing surfaces and harder to check proactively.
- Command-line-only status. It would not satisfy the request to check within Storydesk.

## Constraints and decisions
- Reuse the existing Google OAuth client secret and `work/youtube_token_<account>.json` files.
- Account names and token scopes stay aligned with `storypipe.publish`.
- Refresh only occurs when the user asks the app to check status or when sign-in begins.
- Google account selection and consent remain in the browser.
