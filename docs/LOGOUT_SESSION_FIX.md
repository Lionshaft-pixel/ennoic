# Logout session resurrection — 13 December 2026

Deployed fix: **`fb61aa630f152ee8c3efb9c40051b8ed57e69193`** on `vibecoded`.
Render reports success. All **23 production HTTP/security/asset checks** passed,
including both cookie deletions, anonymous direct login, CSRF, no-cache headers
and exact deployed assets. Google initiation still passes state/nonce, PKCE and
HTTPS callback checks. The owner retested the affected PC after a fresh sign-in
and confirmed it now stays signed out when retrying Get Started and `/login`.
No real production-account credentials were used by the automated checks.

## Reproduction and cause

An isolated browser against unchanged deployed source (`9c25461`, whose
application code matches `dd22412`) reproduced the owner's sequence:

1. Sign in and start a second tab's authenticated `/app` response.
2. Hold that response while signing out through the real settings confirmation
   and CSRF-protected POST. The session cookie is deleted and the first tab is
   anonymous at this point.
3. Release the earlier response. Its signed session cookie restores the prior
   authentication. Get Started and a direct `/login` visit reopen the app.

The app used Flask's client-side signed session cookie. Logout cleared that
browser cookie but did not revoke its authentication server-side. A copied
pre-logout cookie remained accepted for its lifetime. Permanent sessions also
used Flask's default per-response cookie refresh; a response ending after logout
could overwrite cookie deletion. A background `/app` request modifies the
session launch flag as well, so turning off refresh alone is insufficient.

There was a second cookie-clear problem: `logout_user()` sets Flask-Login's
remember-cookie deletion marker, but the following `session.clear()` removed
that marker. Current login routes do not issue remember-me cookies, but any
legacy cookie should still be removed explicitly.

This is a server/session race, not a diagnosis based on browser cache. See
[Flask's concurrent session/save ordering](https://flask.palletsprojects.com/en/stable/api/#flask.sessions.SessionInterface)
and [per-request refresh configuration](https://flask.palletsprojects.com/en/stable/config/#SESSION_REFRESH_EACH_REQUEST).

## Fix

- Successful email and Google login, including post-password-change login, now
  issue an unpredictable session identity backed by an `account_sessions` row.
  The database stores only its SHA-256 digest, owner ID and expiry. Raw session
  identifiers, credentials, verification tokens and password hashes are never
  logged.
- User loading requires the server session to exist and remain unexpired, plus
  the existing verified-email, non-deleted-account and auth-version checks.
  Logout deletes only that session's row. Other devices remain signed in;
  password changes retain their existing account-wide auth-version revocation.
- The cookie session interface refuses to save a revoked session from an old
  response. It does not let the old response erase a newer valid login cookie.
- Unchanged requests no longer refresh permanent cookies. Authentication has
  a server-enforced maximum of twelve hours from sign-in. Expired session rows
  are cleaned up on subsequent sign-ins.
- Logout remains CSRF-protected and is safe to repeat, including for a legacy
  session. It preserves the remember-cookie deletion marker after clearing the
  session; both session and legacy remember cookies expire in the response.
- HTML and API responses explicitly use `Cache-Control: no-store, private`.
  Restored private documents and tabs becoming visible revalidate through an
  uncached `/api/auth/me` request and return to login if signed out. Offline
  network failures keep the existing offline behavior.

Existing pre-fix cookies have no server session identity and cannot be enrolled
implicitly, since that would allow an old cookie to undo logout. **Users with
existing sessions must sign in once after rollout.** Email/password and Google
sign-in remain available; Google account cookies are not cleared or changed.

## Caching and OAuth audit

The service worker caches only public offline HTML/CSS/JS/logo resources. It
does not store auth pages, API responses, application HTML or signed-in state.
Its behavior does not need changing for this fix. Local storage is used for
preferences/conversations, not to authenticate users. HTTP authentication state
is authoritative; no cache clearing or service-worker unregister is required.

`/login` redirects into the app only when the server authenticates a session.
Google OAuth starts from an explicit Google action and retains state, nonce,
PKCE, account binding and HTTPS callback checks. An authenticated-looking old
page cannot create a new Google or email session by itself.

## Validation

- Full Python suite: **181 passed**. JavaScript suite: **62 passed**. Python
  compilation, JavaScript syntax and `git diff --check` passed.
- Before fix: real Chromium race reproduces automatic re-entry from Get Started
  and `/login`; a direct pre-logout cookie replay is also accepted.
- After fix: Chromium and WebKit pass late-response logout, Get Started, direct
  login, restored-page revalidation and a real browser process restart with
  restored cookie/local-storage state. The BFCache event is simulated because
  eligibility varies between browser engines.
- Python regressions cover copied-cookie rejection, another device remaining
  signed in, legacy remember-cookie deletion, legacy-cookie rejection, expiry,
  no-cache API headers, no unnecessary cookie refresh, and an old response not
  overwriting a newer login. Existing registration/verification/reset/email and
  mocked Google/password-setting tests are included in the full suite.
- Node tests cover restoration, uncached state checks, public-page behavior,
  offline behavior and all existing navigation/PWA/task/pricing tests.
- Registration → verification → login and reset → login passed again in desktop
  Chromium and mobile WebKit; password setting, visibility, failure recovery,
  CSRF and session revocation passed.
- The full PWA browser regression passed, including simulated standalone entry,
  mocked Google callback, cookies, offline/privacy/update, logout and disabled
  Android downloads.
- The additive table/index initialization ran twice successfully on an isolated
  Neon branch of production (`br-calm-bread-a1vzqjso`). PostgreSQL session creation,
  authenticated lookup, revocation of one session while another stays valid,
  and expiry all passed. The complete Flask login/logout/copied-cookie flow also
  passed against that PostgreSQL branch. Only synthetic test users there were
  mutated. The temporary branch was removed after testing; production remained
  untouched during those checks.

All local browser/unit tests disable dotenv, use disposable SQLite databases and
mock external transports. Production account creation, email, Google-account
handoff, purchases and cancellation are not used as regression fixtures.

## Rollout

No new secret, Google configuration, billing change, service-worker version or
APK build is required. The existing idempotent database initializer adds the
session table/index on the first dynamic request per worker. The production
branch itself was not migrated during isolated testing. Do not roll back to the
old stateless authentication code as a routine deployment step; it would restore
the cookie-replay vulnerability.

After deployment, verify health/readiness, login/API cache headers, the new
session guard asset and logout cookie expiry without recording cookie values.
The owner should sign in afresh and repeat sign-out → Get Started → direct
`/login` on the affected PC. The APK stays private and its download gate stays
disabled; Realme physical testing remains a separate release gate.
