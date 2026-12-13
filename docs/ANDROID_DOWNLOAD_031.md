# Android v0.3.1 direct download — 13 December 2026

The owner explicitly authorized publication of the existing production-signed
v0.3.1/code 5 artifact, retaining the known Back/OAuth issue. This supersedes the
earlier publication hold. No physical-device testing is claimed.

## Artifact

- Source: `android/build/ennoic-0.3.1-5-20261213173542-UNVERIFIED.apk`.
- Public copy: `static/downloads/ennoic-0.3.1.apk`, 1,394,510 bytes.
- Package: `com.ennoic.app`; version name `0.3.1`; version code `5`.
- Minimum API 24; target API 36.
- SHA-256: `1c9563f695b17c6d812953056b88bce1d5083c77340f7b92514573c411dec35f`.
- Certificate SHA-256:
  `44:E2:21:34:EC:B5:B9:B6:56:DC:B9:0C:D8:AE:8F:61:97:46:9C:EE:8A:38:D9:C6:16:84:84:72:44:DA:B7:53`.
- Existing v0.3.0 release signing identity reused; no rebuild, re-signing, key
  access, generation, overwrite or private signing material in this update.

## Hosting and rollout

The single explicitly allowed APK is checked into Git alongside the public
checksum and release notes. Render serves the fixed download route as an APK
attachment without login or database initialization; HEAD and byte ranges are
supported. All other APKs and signing files remain ignored. The file is versioned
and must not be replaced with different bytes under the same name.

1. Deploy the file and public routes; keep the existing UI download gate closed.
2. Download from production anonymously and verify size, hash and signature.
3. Enable the existing Android option and deploy only that UI/test update.
4. Verify Android browser downloads and unchanged iOS installation guidance.

Public URLs:

- APK: https://ennoic.onrender.com/downloads/ennoic-0.3.1.apk
- SHA-256: https://ennoic.onrender.com/downloads/ennoic-0.3.1.apk.sha256
- Release notes: https://ennoic.onrender.com/downloads/ennoic-0.3.1.txt

## Verification

The existing APK passed `apksigner verify --verbose --print-certs` (v2/v3, single
pinned RSA-3072 signer) and `zipalign -c -P 16 -v 4`. The compiled package/version
and resources confirm the production HTTPS host, `/app` launch URL and production
manifest. No debuggable, testOnly or cleartext opt-in is present in its compiled
manifest. Public Digital Asset Links must retain this release certificate.

Deployment, downloaded-file and browser results will be recorded after rollout.

## Known limitations

Android Back after Google OAuth may return to Google account selection instead
of reliably offering double-back exit. It remains open and appears in the public
release notes. Physical installation/update, real OAuth handoff and system Back
on the Realme Pad X and other phones/tablets are still unverified. Release signing
and a higher version code establish metadata continuity with v0.3.0, not proof
of an actual device update. Debug-signed builds cannot update in place.

Android/Play Protect may warn or block sideloading; installation instructions do
not promise to bypass protections. iOS instructions remain unchanged. Billing,
authentication, native navigation code and all unrelated features are untouched.
