# Ennoic coordinated email/mobile release — 13 December 2026

Web changes are ready for the vibecoded deployment. The Android 0.3.0 / code 4
candidate is signed and passes static build checks, but **is not approved for
distribution**. No APK is hosted, published, attached to a release, or linked
from the website. The Android download button is disabled and has no URL.

## Changes

- Verification mail uses `templates/verification_email.html`, following the
  existing reset email's logo, colors and table layout. It has a 44px-or-larger
  Verify Email Address CTA, one-hour expiry, copyable fallback URL, and the
  existing plain-text alternative. Brevo uses the trusted hosted logo;
  Resend/SMTP retain the CID image. Tokens, expiry checks, rate limits, provider
  fallback order and password-reset template are unchanged.
- Selection/callout suppression applies to non-editable buttons, tabs, switches
  and disclosure controls. Links, message text, code, inputs and editable content
  retain selection. Touch highlight and pressed feedback are visible; keyboard
  focus remains visible. No global selection ban, touch-event cancellation, zoom
  restriction or history manipulation was added.
- Mobile header/drawer padding respects landscape cutouts. The composer keeps
  bottom safe-area padding and at least 16px text, including when a later compact
  rule would otherwise shrink it. Reset/recovery fields also use 16px text.
  Existing VisualViewport keyboard handling, scrolling, reduced-motion support,
  navigation progress, icons and iOS standalone metadata are retained.
- The saved auth page now receives its native form's CSRF field before becoming
  visible. An early submission while enhancement scripts load therefore remains
  protected. The enhancement reuses that field. A browser regression deliberately
  blocks the enhancement script during registration.
- Android browsers show Install Web App plus disabled Download for Android and
  installation/security guidance. iOS shows Add to Home Screen instructions
  instead. Installed windows suppress redundant install controls. There are no
  claims about bypassing Android security checks.
- Release generation uses a separate ignored `android/work/release` project and
  the existing native overlays. The API-27 light navigation-bar attribute was
  moved to `values-v27`; API 24–26 keep readable light icons on a dark bar.

## Completed checks

| Check | Result and scope |
| --- | --- |
| Python full regression | 170 tests passed, disposable SQLite/mocked external services |
| Final auth/email regression | 44 tests passed after final template/form changes |
| Final Digital Asset Links regression | 6 tests passed, including explicit override/revocation and release certificate consistency |
| JavaScript | All 52 Node tests passed: install gating, viewport, navigation, confirmations, worker privacy, billing UI and task state |
| Browser auth | Chromium and Windows Playwright WebKit with iPhone viewport passed registration → verification → login and reset → login; exact password POST and old-session revocation checked |
| Auth loading race | Chromium and WebKit passed native registration with `auth-integration.js` blocked; exactly one CSRF field |
| PWA browser | Passed installability, simulated install prompt, Android disabled download gate, iOS guidance, simulated standalone entry, selection styles, offline recovery, update/cache privacy, task/chat, session persistence and navigation progress; no page errors |
| Dashboard browser | Passed task create/edit/complete/delete, conversation management, chat, settings, memory, mobile swipe/scroll, keyboard/editor interaction and desktop/tablet/phone layouts; AI transport stubbed |
| Android Back browser | Passed real browser CloseWatcher/dialog/navigation tests with modeled native port/clock; no physical exit/toast claim |
| Email layout browser | Passed 320/375/414/768px widths, long fallback URL, blocked-image fallback and CTA size; screenshots in ignored `instance/email-qa` |
| Google sign-in | Local browser/server callback, state/nonce/PKCE/cookies and /app return passed with mocked Google token/identity transport; no live Google account handoff |
| Subscription checkout/cancellation | Python/Node regressions passed with mocked Paddle/provider transport, including checkout intent, reconciliation, webhook authorization/order and cancellation; no live charges or subscriptions changed |
| Android JVM state | All 10 RootBackState checks passed |
| Android Gradle | `assembleRelease lintRelease testReleaseUnitTest` passed; Gradle unit target has no test sources, so JVM checks were run separately |
| Android signing/metadata | Package, code/name, non-debuggable manifest, API24/36 min/target, v2/v3 signature and zip alignment checked; signature verifies across API24–36 |
| Source checks | Python compile, changed JavaScript syntax, PowerShell parse, and `git diff --check` passed |

Tests disable dotenv/credentials and use disposable users/databases; mail and
provider calls are intercepted. No production registration, charge, cancellation
or account mutation was used for routine QA. No keys, password hashes, passwords
or real verification/reset tokens were recorded in QA output.

## Android identity and local candidate

Package: `com.ennoic.app`; release name/code: `0.3.0` / `4`; minimum API 24,
target/compile API 36. Bubblewrap core/CLI 1.28.0, Android Browser Helper 2.8.0,
AGP 8.9.1, Gradle 8.11.1, build tools 35.0.0 and Temurin JDK 17.0.21.1+2.

The first candidate is local only:
`android/build/ennoic-0.3.0-4-20261213160819-UNVERIFIED.apk` (1,390,414 bytes).
SHA-256: `FB6755E9711136B6F804263FFC746EA2E38706CC887FD9A10043880583230DAC`.
A later build produces a separate timestamped candidate; verify its own hash.

Public release certificate SHA-256, pinned in `android/release-signing.json`:

```text
44:E2:21:34:EC:B5:B9:B6:56:DC:B9:0C:D8:AE:8F:61:97:46:9C:EE:8A:38:D9:C6:16:84:84:72:44:DA:B7:53
```

The new RSA-3072 release key (10,000-day validity) is stored outside Git at
`%LOCALAPPDATA%\Ennoic\signing\ennoic-release.jks`, alias `ennoic-release`.
Its random password is Windows DPAPI encrypted in `release-password.dpapi` in
the same restricted directory. ACL inspection showed only the owning Windows
user and SYSTEM. Existing keys and debug artifacts were not overwritten; the
original debug APK's SHA-256 is unchanged. The build script reuses and pins this
identity and refuses missing/mismatched keys; it never generates replacements.
Passwords reach keytool/apksigner through process environment references and
are removed afterward, never placed in Gradle properties or CLI arguments.

**Owner action:** create an encrypted off-machine keystore backup and retain its
password in a secure owner-controlled vault separately. DPAPI recovery is tied
to the Windows identity/machine; copying its ciphertext alone is not a portable
password backup. Perform credential recovery/export locally without console
logging. Never send signing material or passwords in chat or commit them.

The release certificate differs from the old debug certificate. A higher version
code does **not** make the release APK an in-place update over debug-signed
`com.ennoic.app`. Do not uninstall an owner's existing installation automatically.
Use a dedicated test device/profile without that package, then decide the debug
to release migration deliberately. Future release updates must retain this
release key and increase the version code. [Android signing and updates](https://developer.android.com/studio/publish/app-signing)

To rebuild on the owning Windows account, install Android's pinned npm
dependencies, JDK 17, SDK platform 36/build-tools 35.0.0, and restore the same
signing identity if needed, then run:

```powershell
npm --prefix android install --ignore-scripts
powershell -NoProfile -ExecutionPolicy Bypass -File android/build-release.ps1
```

`-JavaHome` and `-AndroidHome` override toolchain paths. The current workstation
can reuse its existing pinned Android npm installation via `NODE_PATH`. The
script builds, lints, aligns, signs and verifies an ignored, timestamped candidate.
It does not install, upload or distribute it. The native launcher, scoped verified
message bridge, HTTPS OAuth callback, Custom Tabs fallback, browser cookies,
navigation and external payment origins remain intact.

Lint has zero errors and 25 warnings: existing vector complexity/size, generated
unused resources, launcher icon recommendations, and the exported AndroidX
PostMessageService required for browser messaging. Its verified-origin/nonce
handshake remains in place. Gradle also reports upstream deprecations; keep the
pinned toolchain rather than upgrading Gradle independently for this release.

## Digital Asset Links and deployment

The default association includes the existing debug certificate and the pinned
release certificate for both URL handling and verified origin messaging. An
explicit `ENNOIC_ANDROID_SHA256_FINGERPRINTS` setting still replaces the defaults;
an empty value still revokes trust. A different package inherits neither key.
If production overrides this variable, the owner must deliberately add the
release fingerprint to that override before device QA. Retire debug trust after
the owner completes migration; the public debug key is not a production identity.

Web deployment uses the existing Render service following `vibecoded`. No new
email service secret is required: retain `BREVO_API_KEY`, the verified sender
`ennoic.app@gmail.com`, existing trusted public origin and fallback configuration.
Check `/healthz`, `/readyz`, the deployed static assets and the public
`/.well-known/assetlinks.json` after rollout. This does not make the APK available.

## Remaining release gates — owner/device access required

1. Confirm actual delivery/rendering in Gmail desktop/mobile and iOS Mail,
   including images blocked, button/text link, one-hour expiry and plain-text
   viewing. Browser layout checks do not substitute for mail-client tests.
   The template uses inline table styles compatible with
   [Gmail's supported CSS](https://developers.google.com/workspace/gmail/design/css).
2. Test real Safari Add to Home Screen and standalone launch/status bar, portrait
   and landscape cutouts, keyboard show/hide/rotation, pinch zoom, scrolling,
   text/code copying and native long-press menus. Windows WebKit/mobile emulation
   cannot reproduce iOS system UI or its keyboard.
3. Connect authorized Android phone and tablet test devices. `adb devices -l`
   currently lists no devices and no emulator/AVD is configured. Check clean
   install, same-release-key reinstall/update, debug-signature incompatibility,
   toolbar-free TWA launch, DAL/message bridge, Back/dialogs, offline recovery,
   cookies/session reuse, email/Google handoff, tasks/chat, payment checkout and
   customer-portal/cancellation return. Use sandbox billing or an owner-controlled
   test subscription; do not create unintended live charges.
4. After these pass, host the exact approved signed file at a stable HTTPS URL.
   Re-download it and compare SHA-256/signature/package/version, response status
   and content type. Only then implement the live download link using that URL
   and retain installation/security guidance. Review Android security prompts;
   no Play Protect bypass is promised or required by this UI.

No physical Android, iPhone, tablet or actual Gmail-client testing was performed
for this update. Historical device reports refer to older debug builds only.
