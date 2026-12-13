from datetime import datetime, timedelta, timezone
from unittest.mock import patch

import account_store
import app
import auth_sessions
from tests.test_accounts import AccountTestCase


class LogoutSessionTests(AccountTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.create_verified_user("logout-tests@example.invalid")
        self.client = app.app.test_client()
        with patch("app.notify_discord"):
            self.log_in_client(self.client, self.user)

    def logout(self, client=None):
        client = client or self.client
        return client.post("/auth/logout", data={"csrf_token": self.csrf_token(client)})

    def test_logout_revokes_restored_cookie_without_logging_out_other_device(self):
        other = app.app.test_client()
        with patch("app.notify_discord"):
            self.log_in_client(other, self.user)
        old_cookie = self.client.get_cookie("session").value
        response = self.logout()
        self.assertEqual(response.status_code, 302)
        self.assertTrue(any("session=" in h and "Max-Age=0" in h for h in response.headers.getlist("Set-Cookie")))
        self.client.set_cookie("session", old_cookie)
        self.assertFalse(self.client.get("/api/auth/me").json["authenticated"])
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertTrue(other.get("/api/auth/me").json["authenticated"])
        with patch("app.notify_discord"):
            self.log_in_client(self.client, self.user)
        self.assertTrue(self.client.get("/api/auth/me").json["authenticated"])

    def test_legacy_remember_cookie_and_legacy_session_cannot_restore_authentication(self):
        from flask_login.utils import encode_cookie
        with app.app.app_context():
            remember = encode_cookie(self.user["id"])
        self.client.set_cookie("remember_token", remember)
        response = self.logout()
        self.assertTrue(any("remember_token=" in h and "Expires=" in h for h in response.headers.getlist("Set-Cookie")))
        self.assertTrue(self.client.get_cookie("remember_token") is None, "Remember-cookie deletion failed")
        self.client.set_cookie("remember_token", remember)
        self.assertFalse(self.client.get("/api/auth/me").json["authenticated"])
        # Legacy cookies have no server session identity. Never implicitly
        # enroll one: doing so would let an old cookie undo a logout.
        with self.client.session_transaction() as state:
            state["_user_id"] = self.user["id"]
            state["account_auth_version"] = self.user["auth_version"]
            state.pop(auth_sessions.SESSION_KEY, None)
        self.assertEqual(self.client.get("/login").status_code, 200)
        self.assertEqual(self.logout().status_code, 302)

    def test_expired_server_session_is_rejected_and_auth_api_is_not_cached(self):
        with self.client.session_transaction() as state:
            digest = auth_sessions.session_hash(state[auth_sessions.SESSION_KEY])
        response = self.client.get("/api/auth/me")
        self.assertTrue(response.json["authenticated"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertFalse(any(h.startswith("session=") for h in response.headers.getlist("Set-Cookie")))
        with account_store.connection() as db:
            db.execute("UPDATE account_sessions SET expires_at = ? WHERE session_hash = ?", (
                (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat(), digest,
            ))
        self.assertFalse(self.client.get("/api/auth/me").json["authenticated"])

    def test_late_response_cannot_set_revoked_cookie_or_delete_newer_login(self):
        with self.client.session_transaction() as state:
            snapshot = dict(state)
        self.logout()
        with patch("app.notify_discord"):
            self.log_in_client(self.client, self.user)
        # Save the late response's old, modified signed session after logout
        # and a newer login, exactly where Flask serializes response cookies.
        stale = app.app.session_interface.session_class(snapshot)
        stale["app_launch"] = True
        with app.app.test_request_context("/app"):
            response = app.app.response_class("late")
            app.app.session_interface.save_session(app.app, stale, response)
        self.assertFalse(response.headers.getlist("Set-Cookie"))
        self.assertTrue(self.client.get("/api/auth/me").json["authenticated"])
