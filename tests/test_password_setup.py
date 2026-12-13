import time
from unittest.mock import Mock, patch

import app
import account_store
from tests.test_accounts import AccountTestCase


GOOGLE_ENV = {"GOOGLE_CLIENT_ID": "local-google-id", "GOOGLE_CLIENT_SECRET": "local-google-secret"}


class PasswordSetupTests(AccountTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.create_verified_user("google-setup@example.com")
        self.client = app.app.test_client()
        self.log_in_client(self.client, self.user)
        self.password = "New-local-password-2026"

    def authorize(self, *, email=None, nonce_valid=True):
        with patch.dict(app.os.environ, GOOGLE_ENV):
            response = self.client.post("/auth/google/reauth", data={"csrf_token": self.csrf_token(self.client)})
            self.assertEqual(response.status_code, 302)
            with self.client.session_transaction() as session:
                oauth = dict(session["google_oauth"])
            token_response = Mock()
            token_response.json.return_value = {"id_token": "local-test-identity"}
            claims = {"nonce": oauth["nonce"] if nonce_valid else "wrong", "email": email or self.user["email"], "email_verified": True, "sub": "stable-google-subject"}
            with patch("app.requests.post", return_value=token_response), patch("google.oauth2.id_token.verify_oauth2_token", return_value=claims):
                return self.client.get("/auth/google/callback", query_string={"state": oauth["state"], "code": "local-test-code"})

    def submit(self, **values):
        body = {"new_password": self.password, "confirm_password": self.password, **values}
        return self.client.post("/api/account/password/set", json=body, headers={"X-CSRFToken": self.csrf_token(self.client)})

    def test_requires_current_password_or_new_google_confirmation_and_csrf(self):
        self.assertEqual(self.submit().status_code, 403)
        self.assertEqual(self.client.post("/auth/google/reauth").status_code, 400)
        self.assertEqual(self.client.post("/api/account/password/set", json={}).status_code, 400)
        self.assertEqual(self.submit(current_password="wrong").status_code, 403)
        self.assertEqual(self.submit(current_password="correct-horse-battery-7").status_code, 200)

    def test_google_confirmation_sets_password_revokes_other_sessions_and_preserves_google(self):
        # The Google-only account has a randomly assigned, unknown credential,
        # matching the existing OAuth account creation model. Never bypass checks.
        account_store.update_password(self.user["id"], "Unknown-provider-generated-password-2026")
        user = account_store.get_user(self.user["id"])
        with self.client.session_transaction() as session:
            session["account_auth_version"] = user["auth_version"]
        other = app.app.test_client()
        with self.client.session_transaction() as session:
            old_session = dict(session)
        with other.session_transaction() as session:
            session.update(old_session)
        reset_token = app._create_email_token(user, "reset")
        self.assertIn("password=confirmed", self.authorize().location)
        self.assertEqual(self.submit(confirm_password="different-password").status_code, 400)
        self.assertEqual(self.submit(new_password="short", confirm_password="short").status_code, 400)
        self.assertEqual(self.submit().status_code, 200)
        self.assertTrue(self.client.get("/api/auth/me").get_json()["authenticated"])
        self.assertFalse(other.get("/api/auth/me").get_json()["authenticated"])
        self.assertIsNone(app._consume_email_token(reset_token, "reset", max_age=1800))
        self.assertTrue(account_store.verify_password(account_store.get_user(user["id"]), self.password))
        self.assertEqual(self.submit().status_code, 403)
        with patch.dict(app.os.environ, GOOGLE_ENV):
            google = app.app.test_client()
            google.get("/auth/google")
            with google.session_transaction() as session:
                oauth = dict(session["google_oauth"])
            response = Mock()
            response.json.return_value = {"id_token": "local-test-identity"}
            claims = {"nonce": oauth["nonce"], "email": user["email"], "email_verified": True, "sub": "stable-google-subject"}
            with patch("app.requests.post", return_value=response), patch("google.oauth2.id_token.verify_oauth2_token", return_value=claims):
                google.get("/auth/google/callback", query_string={"state": oauth["state"], "code": "local-test-code"})
            self.assertTrue(google.get("/api/auth/me").get_json()["authenticated"])

    def test_wrong_google_identity_nonce_and_expired_grant_fail_closed(self):
        for values in ({"email": "different@example.com"}, {"nonce_valid": False}):
            self.assertIn("password=failed", self.authorize(**values).location)
            self.assertEqual(self.submit().status_code, 403)
        self.authorize()
        with self.client.session_transaction() as session:
            session["password_setup_grant"] = {**session["password_setup_grant"], "confirmed_at": int(time.time()) - 301}
        self.assertEqual(self.submit().status_code, 403)
        with self.client.session_transaction() as session:
            session["password_setup_grant"] = {**session["password_setup_grant"], "confirmed_at": int(time.time()) + 60}
        self.assertEqual(self.submit().status_code, 403)

    def test_password_grant_is_bound_to_version_and_database_update_is_atomic(self):
        self.authorize()
        version = self.user["auth_version"]
        self.assertTrue(account_store.update_password(self.user["id"], self.password, expected_auth_version=version))
        self.assertFalse(account_store.update_password(self.user["id"], "Another-local-password-2026", expected_auth_version=version))
        self.assertTrue(account_store.verify_password(account_store.get_user(self.user["id"]), self.password))
        self.assertFalse(self.client.get("/api/auth/me").get_json()["authenticated"])

    def test_native_form_fallback_and_public_recovery_copy_are_private(self):
        response = self.client.post("/account/set-password", data={
            "csrf_token": self.csrf_token(self.client), "current_password": "correct-horse-battery-7",
            "new_password": self.password, "confirm_password": self.password,
        })
        self.assertEqual(response.status_code, 303)
        self.assertIn("password=saved", response.location)
        responses = []
        for email in (self.user["email"], "unknown@example.com"):
            client = app.app.test_client()
            with patch("app._send_token_email", return_value=True):
                r = client.post("/auth/password-reset", data={"csrf_token": self.csrf_token(client), "email": email})
            responses.append((r.status_code, self.auth_context(r)["notice"]))
        self.assertEqual(responses[0], responses[1])
