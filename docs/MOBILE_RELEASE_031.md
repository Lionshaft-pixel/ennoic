# Ennoic v0.3.1 — 13 December 2026

Publication update: the owner subsequently authorized distribution of this exact
signed artifact with the known Back/OAuth issue retained. The original physical
test limitations below still apply. See [Android publication](ANDROID_DOWNLOAD_031.md)
for the current download and release checks; this supersedes the earlier hold.

The reviewed update `dd22412` is deployed on Render via empty trigger commit
`58a7318d945157c36aaf0a5c1d75175fffad8ea5` from `vibecoded`. The trigger's Git
tree is identical to `dd22412`; it changes no files. Render reports success.
The owner completed the quantity-only dashboard change, and production Paddle
previews now confirm minimum 1 / maximum 1. The signed Android candidate remains
local and **UNVERIFIED: do not distribute**. Direct APK download remains disabled.

## Changes

- Android's verified native message channel now retries a bounded handshake
  after document navigation, OAuth return and tab restoration. Existing origin
  validation, target-origin restriction, random nonce, increasing request IDs,
  acknowledgement timeout and owned-task check remain intact. The web observer
  survives saved-document replacement, and same-document navigation restores its
  CloseWatcher. Native diagnostics contain fixed event names/booleans; web
  diagnostics expose only support/connection/acknowledgement booleans.
- Removed the orange native tap highlight and the recently added coarse-pointer
  opacity effect. Keyboard focus, existing selected/pressed/disabled semantics,
  text selection, copying and native scrolling/zoom remain available.
- Account settings retain nickname editing and show remaining AI requests plus
  reset date instead of percentage/progress duplication. Values come from the
  entitlement response; quota configuration and enforcement are unchanged.
- Optional password setting accepts either the existing password or a new,
  account-bound Google OAuth confirmation. OAuth state, nonce, PKCE, verified
  email, current account/version and a ten-minute round-trip window are checked.
  Confirmation grants expire in five minutes. An atomic auth-version comparison
  makes successful changes single-use, revokes other sessions/reset tokens and
  rotates the current session/CSRF token. Google sign-in remains available.
  No provider flag or database migration is required. Google may reuse its SSO
  session: this confirms the identity through a fresh OAuth round trip; it does
  not promise that Google will force a password or MFA challenge.
- Reset and settings password fields have accessible show/hide controls. Shared
  auth form enhancement displays `Continuing...`, blocks repeat submissions and
  restores controls after errors, canceled navigation or BFCache restoration.
  Credential and CSRF fields stay enabled. Native POST fallback remains intact.
  Login/reset/resend responses keep account existence private.
- Offline recovery follows the existing warm/dark/yellow visual identity with
  local CSS/SVG, an accessible retry link, live connectivity status and safe-area
  spacing. The public-only service-worker cache is bumped to v2. Authenticated
  pages, messages, tokens and API responses are still never cached.
- Pricing uses the existing configured Paddle price ID and Paddle's formatted
  preview amounts. India shows the returned total including GST. US customers
  see the returned base subtotal with `+ applicable taxes` for location/exclusive
  tax mode. Explicit inclusive mode and other regions show the provider total
  with an inclusive tax label; explicit exclusive mode uses the provider subtotal
  and an applicable-tax label. The checkout address remains authoritative. No
  duplicate price table, frontend tax calculation or live price change was added.
- Checkout starts at quantity 1 and is disabled unless Paddle's returned price
  minimum/maximum are exactly 1 and a localized display amount is available.
  The server rejects altered checkout-intent quantities; webhook/reconciliation
  item validation rejects multiple items and quantities other than integer 1.
  Invalid data cannot activate Pro. Existing subscriptions are not repriced,
  resized or canceled by this update.

## Paddle investigation and owner action

Read-only production `Paddle.PricePreview` calls used the website's existing
public client token and configured price `pri_01m7nq7a8ttaecgdrmz3gc08qj`.
No checkout, transaction, charge or provider setting was created or changed.
The price's tax mode was `location`; base unit price was USD 499 minor units.

| Synthetic preview address | Subtotal | Tax | Total |
| --- | ---: | ---: | ---: |
| India, 110001 | ₹151.69 | ₹27.31 (18%) | ₹179.00 |
| US, New York 10001 | $4.99 | $0.44 | $5.43 |
| US, Oregon 97201 | $4.99 | $0.00 | $4.99 |
| Germany, 10115 | $4.19 | $0.80 | $4.99 |

The old page always used `formattedTotals.subtotal`, causing the Indian display
bug. Paddle already calculates ₹179 gross; the evidence does not justify changing
any amount or tax mode. A preview uses Paddle's calculation engine, but this is
not a completed real checkout or charge verification.

At initial inspection, the production price allowed minimum 1 / maximum 999999. Paddle's
documented overlay settings do not provide a switch to disable quantity editing;
the provider price itself must enforce the range. The owner approved **only**
changing those two limits to 1 and completed that change in the dashboard.
**Do not request or configure a live API key.** Fresh read-only production previews
independently verified both limits are 1. A quantity-2 preview returns HTTP400
with `transaction_item_quantity_out_of_range`. Base USD499 minor units, regional
amounts and `location` tax mode remain unchanged. No credentials were requested
or configured for this check; it used the website's existing public client token.

References: [Paddle automatic tax localization](https://developer.paddle.com/changelog/2025/automatic-tax-inclusive-exclusive-prices/),
[PricePreview](https://developer.paddle.com/paddle-js/methods/paddle-pricepreview/),
[checkout quantities](https://developer.paddle.com/build/checkout/pass-update-checkout-items/).

## Completed QA

All local tests isolate credentials, disable dotenv and use disposable SQLite
accounts/databases with external email, identity, AI and billing transport mocked.
Browser error reporting avoids credential values and token URLs.

| Check | Result and scope |
| --- | --- |
| Python | 177 tests passed; account verification/reset/login, password setting/CSRF/expiry/wrong identity/session revocation/concurrent version checks, email providers, billing webhook/reconciliation/cancellation and DAL |
| JavaScript | 59 Node tests passed; native bridge validation/reconnect, auth loading/duplicates/restoration/visibility, pricing/tax/quantity, PWA privacy and existing task state |
| Auth browsers | Chromium desktop and Windows WebKit with iPhone viewport passed registration → verification → login and reset → login; enhancement-script failure/native POST/CSRF, loading/duplicate handoff, settings password API/network failure recovery and show/hide checked |
| PWA browser | Passed installability, worker v1→v2 update/cache privacy, offline retry/recovery, sign-out, mobile layout/selection, Android download gate, iOS instructions, simulated standalone and existing task/chat/session flows; no page errors |
| Dashboard browser | Passed existing desktop/tablet/mobile task/chat/history/settings/memory/scroll/editor regressions with stubbed AI; no page errors |
| Android Back browser | Real Chromium CloseWatcher passed with modeled native channel: dialogs, ordinary navigation, stale bridge, Google/provider predecessor and root arm/exit; no physical toast/activity-exit claim |
| Android JVM | RootBackState 10 checks and ChannelRecoveryState 5 checks passed |
| Android Gradle | `assembleRelease lintRelease testReleaseUnitTest` passed; 0 lint errors, 25 existing/generated warnings. Gradle's unit target has no sources; JVM checks ran separately |
| APK | Package/version/min/target SDK checked; alignment and v2/v3 signing verified, including API24–36 verification; no debuggable manifest flag |
| Production read-only | `/healthz`, `/readyz` and assetlinks returned 200; the release certificate is present for `com.ennoic.app` verified origin messaging |
| Post-deployment production | All 37 HTTP/security/asset checks passed: public pages, exact approved static assets, login CSRF/cookie protections, uniform invalid-credential response, invalid-email validation, anonymous account/billing guards, Google state/nonce/PKCE/HTTPS callback, offline v2, disabled APK download and release DAL |
| Live regional pricing | Deployed pricing controller evaluated with fresh production Paddle previews for India, two US states, Germany, Canada and Australia; India displays ₹179.00 including GST, US $4.99 + applicable taxes. Provider quantity2 rejection and frontend fail-closed behavior passed; no checkout opened |
| Source | Python compilation, changed JavaScript syntax checks and `git diff --check` passed |

WebKit/mobile emulation is not a physical iPhone. Modeled native browser tests
cannot prove a TWA's real system Back dispatch. No physical-device, real Google
account handoff, live payment/cancellation or actual email-client test was
performed for v0.3.1. Earlier email/mobile limitations remain in
[MOBILE_RELEASE_030.md](MOBILE_RELEASE_030.md).

## Android candidate and physical verification

Package `com.ennoic.app`, version **0.3.1 / code 5**, min API24, target API36.
Local candidate:

`android/build/ennoic-0.3.1-5-20261213173542-UNVERIFIED.apk`

SHA-256: `1C9563F695B17C6D812953056B88BCE1D5083C77340F7B92514573C411DEC35F`.
The existing release signing identity was reused, not generated or overwritten.
It stays outside Git with the existing DPAPI-protected credential. Back up the
keystore and recoverable password securely as documented for v0.3.0.

Certificate SHA-256:
`44:E2:21:34:EC:B5:B9:B6:56:DC:B9:0C:D8:AE:8F:61:97:46:9C:EE:8A:38:D9:C6:16:84:84:72:44:DA:B7:53`.

This matches the owner's v0.3.0/code4 production-signed candidate and code 5 is
higher, establishing signing/version compatibility. Installation compatibility
still needs an actual `adb install -r` test. Old debug-signed APKs cannot update
in place to this release certificate; never uninstall an existing app silently.

Investigation found a recovery gap: v0.3.0 requested a channel once, while Chromium
closes message channels across committed document navigation. Delayed/lost port
delivery or service rebinding on OAuth return could leave the root unbridged.
The bounded retry addresses that gap. It is a **candidate cause**, not a confirmed
diagnosis of the owner's device until logs and system Back are tested there.
See [Chromium channel lifecycle source](https://chromium.googlesource.com/chromium/src/+/main/chrome/android/java/src/org/chromium/chrome/browser/browserservices/PostMessageHandler.java)
and [TWA messaging](https://developer.chrome.com/docs/android/post-message-twa).

The Realme Pad X / Android12 is not currently connected (`adb devices -l` empty).
USB testing is now required. Run full acceptance against the deployed v0.3.1 web
assets now that the quantity prerequisite is complete:

1. Connect and authorize USB debugging. Inspect the installed package/version,
   signing identity and Chrome version before installing; retain app data.
2. Install this exact candidate with `adb install -r`; never uninstall to work
   around a signature mismatch. Verify full-screen DAL launch and cookie reuse.
3. Sign in using Google without recording credentials, provider URLs, codes or
   tokens. After returning to authenticated `/app`, first system Back must show
   `Press back again to exit`; a second within two seconds must close only
   Ennoic's task. A delayed second press must re-arm. Google selection must not
   reappear. Repeat after background/foreground and a cold start.
4. Verify dialogs close first, tasks/chat/settings/history navigate normally,
   ordinary Chrome Back remains normal, offline/retry works, selection/copying
   and focus remain accessible. Check phone and tablet layouts.
5. Check Google password confirmation, reset/login, session persistence and
   sandbox checkout/portal/cancellation return without unintended live changes.
   Inspect only the fixed `EnnoicBack` event logs and boolean web diagnostics;
   avoid full logcat/access/network captures containing authentication URLs.

Do not host, publish, attach or enable the direct download until these checks
pass. Existing Download for Android remains disabled with no URL.

## Web rollout versus APK rebuild

The original coordinated commit used Render's documented `[skip render]` marker
to hold rollout until quantity limits were correct. After owner confirmation and
the read-only provider recheck, empty commit `58a7318` triggered the existing
Git-to-Render deployment pipeline. Its tree hash
`28ee0b3658919af3d90f102497aa1382956fb923` matches `dd22412` exactly. No auto-deploy
setting, secret or application file was changed by the trigger. Render's
deployment record reports success, and the served changed static assets match
the approved source. A later documentation-only commit records these results
with `[skip render]` and does not redeploy the application.
See [Render skip-deploy documentation](https://render.com/docs/deploys#skipping-an-auto-deploy).
Retain existing Brevo,
Google, Paddle and public-origin configuration; no new secrets or migration are
required. Verify health/readiness, auth/settings/pricing/offline assets and DAL.
The checkout guard fails closed on missing preview/incorrect provider limits.

Web assets, pricing display, password settings, usage and offline recovery update
through Render. Native recovery requires the separately built code5 APK; a web
deploy alone does not update the installed v0.3.0 native launcher. Rebuild using
`android/build-release.ps1` with the pinned existing signing identity/toolchain.
Only device-tested and explicitly approved artifacts may later be distributed.

## Changed files

- Account/security: `app.py`, `account_store.py`, `static/auth-forms.js`,
  `static/auth-integration.js`, `static/app-welcome.js`,
  `templates/_pwa_head.html`, `templates/authentication.html`,
  `templates/app_welcome.html`, `templates/settings.html`, `static/settings.js`,
  `static/settings.css`, `static/i18n.js`.
- Pricing: `paddle_billing.py`, `static/pricing-region.js`,
  `templates/pricing.html`.
- Mobile/offline: `static/app-navigation.css`, `static/mobile-responsive.css`,
  `static/pwa/offline.html`, `static/pwa/offline.css`, `static/pwa/offline.js`,
  `static/pwa/service-worker.js`.
- Android: `static/android-back.js`,
  `android/java/com/ennoic/app/LauncherActivity.java`,
  `android/java/com/ennoic/app/ChannelRecoveryState.java`,
  `android/release.config.json`, `android/tests/ChannelRecoveryStateTest.java`.
- QA: `tests/test_accounts.py`, `tests/test_password_setup.py`,
  `tests/test_paddle_billing.py`, `tests/auth_forms.test.cjs`,
  `tests/android_back.test.cjs`, `tests/pricing_region.test.cjs`,
  `scripts/auth_browser_smoke.py`, `scripts/pwa_browser_smoke.py`, and this report.

The root workspace's unrelated billing/PayU/storage edits were not included.
