import json
import hashlib
import os
from pathlib import Path
import re
import struct
import tempfile
import unittest
from unittest.mock import patch

import app
import account_store


class PwaTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        environment = patch.dict(os.environ, {
            "ENNOIC_TASK_DB": str(Path(directory.name) / "pwa.sqlite3"),
            "ENNOIC_ANDROID_SHA256_FINGERPRINTS": "",
            "ENNOIC_ANDROID_PACKAGE_ID": "com.ennoic.app",
        })
        environment.start()
        self.addCleanup(environment.stop)
        app.app.config.update(TESTING=True, RATELIMIT_ENABLED=False, WTF_CSRF_ENABLED=True)
        app.limiter.enabled = False
        app._initialized_databases.clear()
        self.client = app.app.test_client()

    def test_manifest_identity_scope_and_real_icons(self):
        response = self.client.get("/manifest.webmanifest")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/manifest+json")
        manifest = json.loads(response.data)
        self.assertEqual((manifest["name"], manifest["short_name"]), ("Ennoic", "Ennoic"))
        self.assertEqual((manifest["id"], manifest["start_url"], manifest["scope"]), ("/", "/app", "/"))
        self.assertEqual(manifest["display"], "standalone")
        self.assertFalse(manifest["prefer_related_applications"])
        self.assertEqual({icon["purpose"] for icon in manifest["icons"]}, {"any", "maskable"})
        for icon in manifest["icons"] + [{"src": "/static/pwa/icons/apple-touch-icon.png", "sizes": "180x180"}]:
            asset = self.client.get(icon["src"])
            self.assertEqual(asset.status_code, 200)
            self.assertEqual(asset.data[:8], b"\x89PNG\r\n\x1a\n")
            size = struct.unpack(">II", asset.data[16:24])
            self.assertEqual("x".join(map(str, size)), icon["sizes"])

    def test_public_resources_work_without_database_or_session(self):
        paths = ["/manifest.webmanifest", "/service-worker.js", "/offline", "/.well-known/assetlinks.json",
                 "/static/pwa/offline.css", "/static/pwa/offline.js", "/static/email/ennoic-logo.png"]
        with patch("app.account_store.initialize", side_effect=AssertionError("Database must not be used")):
            for path in paths:
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200, path)
                self.assertNotIn("Set-Cookie", response.headers, path)
        worker = self.client.get("/service-worker.js")
        self.assertEqual(worker.mimetype, "application/javascript")
        self.assertEqual(worker.headers["Service-Worker-Allowed"], "/")
        self.assertIn("no-cache", worker.headers["Cache-Control"])
        self.assertIn("worker-src 'self'", worker.headers["Content-Security-Policy"])

    def test_metadata_on_public_and_signed_in_pages_and_session_survives(self):
        for path in ["/", "/login", "/pricing", "/terms", "/privacy", "/refund-policy"]:
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200, path)
            self.assertIn(b'rel="manifest" href="/manifest.webmanifest"', response.data)
            self.assertIn(b'apple-touch-icon', response.data)
            self.assertIn(b'/static/pwa/pwa.js', response.data)
        token = re.search(rb'<meta name="csrf-token" content="([^"]+)"', self.client.get("/login").data)[1].decode()
        user = account_store.create_user("pwa-regression@example.com", "pwa-test-password-987")
        account_store.verify_email(user["id"])
        login = self.client.post("/auth/login", data={
            "csrf_token": token, "email": user["email"], "password": "pwa-test-password-987",
        })
        self.assertEqual(login.status_code, 302)
        for path in ["/", "/settings", "/manifest.webmanifest", "/service-worker.js", "/offline"]:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").get_json()["user"]["email"], user["email"])
        home = self.client.get("/")
        self.assertIn("no-store", home.headers["Cache-Control"])
        self.assertIn(b'rel="manifest"', home.data)

    def test_assetlinks_retains_debug_and_adds_the_pinned_release_identity(self):
        with patch.dict(os.environ):
            os.environ.pop("ENNOIC_ANDROID_SHA256_FINGERPRINTS", None)
            os.environ.pop("ENNOIC_ANDROID_PACKAGE_ID", None)
            with patch("app.account_store.initialize", side_effect=AssertionError("Database must not be used")):
                response = self.client.get("/.well-known/assetlinks.json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "application/json")
        self.assertNotIn("Set-Cookie", response.headers)
        self.assertIn("must-revalidate", response.headers["Cache-Control"])
        self.assertEqual(response.get_json(), [{
            "relation": ["delegate_permission/common.handle_all_urls",
                         "delegate_permission/common.use_as_origin"],
            "target": {
                "namespace": "android_app",
                "package_name": "com.ennoic.app",
                "sha256_cert_fingerprints": [
                    "60:F5:54:7E:71:0B:4A:3C:D0:6C:0F:8D:CB:8F:EB:80:"
                    "17:6C:65:D7:7E:D8:21:C1:9A:4B:0E:75:72:2A:78:98",
                    "44:E2:21:34:EC:B5:B9:B6:56:DC:B9:0C:D8:AE:8F:61:"
                    "97:46:9C:EE:8A:38:D9:C6:16:84:84:72:44:DA:B7:53",
                ],
            },
        }])
        import json
        from pathlib import Path
        identity = json.loads((Path(__file__).resolve().parents[1] / "android/release-signing.json").read_text())
        target = response.get_json()[0]["target"]
        self.assertEqual(identity["packageId"], target["package_name"])
        self.assertEqual(identity["certificateSha256"], target["sha256_cert_fingerprints"][1])

    def test_android_download_is_anonymous_exact_artifact_and_supports_resume(self):
        expected_hash = "1c9563f695b17c6d812953056b88bce1d5083c77340f7b92514573c411dec35f"
        path = "/downloads/ennoic-0.3.1.apk"
        with patch("app.account_store.initialize", side_effect=AssertionError("Database must not be used")):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.mimetype, "application/vnd.android.package-archive")
            self.assertEqual(response.headers["Content-Disposition"], 'attachment; filename=ennoic-0.3.1.apk')
            self.assertNotIn("Set-Cookie", response.headers)
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(len(response.data), 1394510)
            self.assertEqual(hashlib.sha256(response.data).hexdigest(), expected_hash)
            head = self.client.head(path)
            self.assertEqual(head.status_code, 200)
            self.assertEqual(int(head.headers["Content-Length"]), len(response.data))
            self.assertEqual(head.data, b"")
            partial = self.client.get(path, headers={"Range": "bytes=0-31"})
            self.assertEqual(partial.status_code, 206)
            self.assertEqual(partial.headers["Content-Range"], "bytes 0-31/1394510")
            self.assertEqual(partial.data, response.data[:32])
            self.assertEqual(self.client.get(path, headers={"Range": "bytes=1394510-"}).status_code, 416)
            checksum = self.client.get(path + ".sha256")
            self.assertEqual(checksum.status_code, 200)
            self.assertEqual(checksum.mimetype, "text/plain")
            self.assertEqual(checksum.data.decode().strip(), expected_hash + "  ennoic-0.3.1.apk")
            notes = self.client.get("/downloads/ennoic-0.3.1.txt")
            self.assertEqual(notes.status_code, 200)
            self.assertEqual(notes.mimetype, "text/plain")
            self.assertIn(b"Google account selection", notes.data)
            self.assertIn(b"remain unverified", notes.data)
            self.assertNotIn("Set-Cookie", notes.headers)

    def test_android_download_does_not_expose_arbitrary_files(self):
        for path in ["/downloads/ennoic-release.jks", "/downloads/.env",
                     "/downloads/../android/release-signing.json", "/downloads/another.apk"]:
            self.assertEqual(self.client.get(path).status_code, 404, path)

    def test_assetlinks_does_not_reuse_test_certificate_for_another_package(self):
        with patch.dict(os.environ, {"ENNOIC_ANDROID_PACKAGE_ID": "com.example.other"}):
            os.environ.pop("ENNOIC_ANDROID_SHA256_FINGERPRINTS", None)
            self.assertEqual(self.client.get("/.well-known/assetlinks.json").get_json(), [])

    def test_assetlinks_explicit_override_replaces_or_revokes_default_trust(self):
        # setUp's explicit empty setting must revoke the checked-in association.
        self.assertEqual(self.client.get("/.well-known/assetlinks.json").get_json(), [])
        fingerprint = ":".join(["AB"] * 32)
        second_fingerprint = ":".join(["CD"] * 32)
        with patch.dict(os.environ, {
            "ENNOIC_ANDROID_SHA256_FINGERPRINTS": f"{fingerprint.lower()}, {fingerprint}, {second_fingerprint}",
            "ENNOIC_ANDROID_PACKAGE_ID": "com.example.release",
        }):
            response = self.client.get("/.well-known/assetlinks.json")
        self.assertEqual(response.mimetype, "application/json")
        self.assertEqual(response.get_json()[0]["relation"], [
            "delegate_permission/common.handle_all_urls",
            "delegate_permission/common.use_as_origin",
        ])
        target = response.get_json()[0]["target"]
        self.assertEqual(target["package_name"], "com.example.release")
        self.assertEqual(target["sha256_cert_fingerprints"], [fingerprint, second_fingerprint])
        for values in [{"ENNOIC_ANDROID_SHA256_FINGERPRINTS": "placeholder"}, {
            "ENNOIC_ANDROID_SHA256_FINGERPRINTS": fingerprint,
            "ENNOIC_ANDROID_PACKAGE_ID": "invalid/package",
        }]:
            with patch.dict(os.environ, values), self.assertLogs(app.app.logger, level="ERROR"):
                self.assertEqual(self.client.get("/.well-known/assetlinks.json").get_json(), [])


if __name__ == "__main__":
    unittest.main()
