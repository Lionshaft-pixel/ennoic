import re
from unittest.mock import patch

import account_store
import app
from tests.test_accounts import AccountTestCase


class ContinueAuthenticationTests(AccountTestCase):
    password = "  Exact+Password&=café-123  "

    def setUp(self):
        super().setUp()
        for target, value in (("app._email_delivery_configured", True), ("app.notify_discord", None)):
            mock = patch(target, return_value=value)
            mock.start()
            self.addCleanup(mock.stop)
        delivery = patch("app._send_account_email", return_value=True)
        self.email = delivery.start()
        self.addCleanup(delivery.stop)

    def email_path(self):
        link = re.search(r"https?://[^\s]+", self.email.call_args.args[2]).group()
        from urllib.parse import urlsplit
        return urlsplit(link).path

    def continue_with(self, client, email, password):
        return client.post("/auth/continue", data={
            "csrf_token": self.csrf_token(client), "email": email, "password": password,
        })

    def test_registration_verification_then_continue_login_normalizes_email_only(self):
        for index, registration in enumerate(("/auth/continue", "/auth/register")):
            with self.subTest(registration=registration):
                client = app.app.test_client()
                email = f"continue-flow-{index}@example.com"
                response = client.post(registration, data={
                    "csrf_token": self.csrf_token(client),
                    "email": "  " + email.upper() + "  ", "password": self.password,
                })
                self.assertEqual(response.status_code, 202)
                user = account_store.get_user_by_email(email)
                self.assertEqual(user["email"], email)
                self.assertFalse(user["email_verified"])
                self.assertTrue(user["password_hash"].startswith("pbkdf2:sha256:600000$"))
                self.assertTrue(account_store.verify_password(user, self.password))
                self.assertFalse(account_store.verify_password(user, self.password.strip()))
                self.assertFalse(client.get("/api/auth/me").get_json()["authenticated"])
                verification = self.email_path()
                self.assertEqual(client.get(verification).status_code, 200)
                self.assertTrue(account_store.get_user(user["id"])["email_verified"])
                self.assertEqual(client.get(verification).status_code, 400)
                signed_in = self.continue_with(client, "\t" + email.upper() + " ", self.password)
                self.assertEqual(signed_in.status_code, 302)
                self.assertEqual(signed_in.location, "/onboarding/nickname")
                self.assertEqual(client.get("/api/auth/me").get_json()["user"]["id"], user["id"])

    def test_reset_then_continue_login_uses_new_password_and_revokes_existing_sessions(self):
        user = account_store.create_user("reset-continue@example.com", self.password)
        account_store.verify_email(user["id"])
        old_session = app.app.test_client()
        self.assertEqual(self.continue_with(old_session, user["email"], self.password).status_code, 302)
        client = app.app.test_client()
        response = client.post("/auth/password-reset", data={
            "csrf_token": self.csrf_token(client), "email": "  RESET-CONTINUE@EXAMPLE.COM ",
        })
        self.assertEqual(response.status_code, 202)
        reset = self.email_path()
        new_password = "  Exact+NEW&=café-789  "
        response = client.post(reset, data={
            "csrf_token": self.csrf_token(client, reset), "password": new_password,
        })
        self.assertEqual(response.status_code, 200)
        self.assertIn("Your password has been changed", self.auth_context(response)["notice"])
        updated = account_store.get_user(user["id"])
        self.assertNotEqual(updated["password_hash"], user["password_hash"])
        self.assertEqual(updated["auth_version"], user["auth_version"] + 1)
        self.assertTrue(updated["email_verified"])
        self.assertFalse(old_session.get("/api/auth/me").get_json()["authenticated"])
        self.assertEqual(self.continue_with(client, user["email"], self.password).status_code, 202)
        self.assertFalse(client.get("/api/auth/me").get_json()["authenticated"])
        self.assertEqual(self.continue_with(client, user["email"].upper(), new_password).status_code, 302)
        self.assertTrue(client.get("/api/auth/me").get_json()["authenticated"])
        self.assertEqual(client.post(reset, data={
            "csrf_token": self.csrf_token(client), "password": "another-valid-password-123",
        }).status_code, 400)

    def test_failure_reasons_are_private_and_public_responses_remain_uniform(self):
        verified = self.create_verified_user("private-verified@example.com")
        pending = account_store.create_user("private-pending@example.com", self.password)
        client = app.app.test_client()
        notices = []
        records = []
        for reason, email, password in (
            ("user_not_found", "private-unknown@example.com", self.password),
            ("password_mismatch", verified["email"], self.password),
            ("unverified_account", pending["email"], self.password),
        ):
            with self.subTest(reason=reason), self.assertLogs(app.app.logger, level="WARNING") as logs:
                response = self.continue_with(client, email, password)
            self.assertEqual(response.status_code, 202)
            public_context = self.auth_context(response)
            public_context.pop("csrfToken")  # The signed timestamp changes between requests.
            notices.append(public_context)
            self.assertFalse(client.get("/api/auth/me").get_json()["authenticated"])
            self.assertIn(
                f"account_authentication_failed endpoint=continue_auth reason={reason}", "\n".join(logs.output)
            )
            records.extend(logs.records)
            self.assertNotIn(email.encode(), response.data)
            self.assertNotIn(reason.encode(), response.data)
        self.assertEqual(notices[0], notices[1])
        self.assertEqual(notices[1], notices[2])
        diagnostic = "\n".join(record.getMessage() for record in records)
        for secret in (self.password, verified["email"], pending["email"], verified["password_hash"],
                       pending["password_hash"], "private-unknown@example.com"):
            self.assertNotIn(secret, diagnostic)
        for record in records:
            self.assertIsNone(record.exc_info)

    def test_continue_requires_csrf_and_a_verified_account(self):
        user = account_store.create_user("pending-continue@example.com", self.password)
        client = app.app.test_client()
        self.assertEqual(client.post("/auth/continue", data={
            "email": user["email"], "password": self.password,
        }).status_code, 400)
        self.assertEqual(self.continue_with(client, user["email"], self.password).status_code, 202)
        self.assertFalse(client.get("/api/auth/me").get_json()["authenticated"])
        self.assertEqual(client.get("/auth/verify/invalid-token").status_code, 400)
        self.assertFalse(account_store.get_user(user["id"])["email_verified"])
