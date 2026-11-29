import json
import os
from datetime import datetime, timezone
from unittest.mock import patch
import account_store
import app
import calendar_context
import main
from test_accounts import AccountTestCase


class MemoryNicknameTests(AccountTestCase):
    def setUp(self):
        super().setUp()
        self.user = self.create_verified_user("notes@example.com")
        self.other = self.create_verified_user("other-notes@example.com")
        self.client = app.app.test_client()
        self.log_in_client(self.client, self.user)
        self.headers = {"X-CSRFToken": self.csrf_token(self.client, "/")}

    def test_independent_arbitrary_entries_crud_isolation_duplicate_and_limits(self):
        url = "/api/account/memories"
        notes = ["I prefer dark mode.", "My favorite programming language is Python.", "I'm working on a project called Ennoic."]
        for note in notes:
            response = self.client.post(url, json={"content": note}, headers=self.headers)
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.json["memory"]["content"], note)
        self.assertEqual(len(account_store.list_memories(self.user["id"])), 3)
        memory = response.json["memory"]
        self.assertEqual(account_store.list_memories(self.other["id"]), [])
        self.assertIsNone(account_store.update_memory(self.other["id"], memory["id"], {"content": "stolen"}))
        self.assertFalse(account_store.delete_memory(self.other["id"], memory["id"]))
        self.assertEqual(self.client.post(url, json={"content": notes[0]}, headers=self.headers).status_code, 200)
        edited = "I prefer detailed answers about Python, including precise examples, punctuation & <literal text>."
        self.assertEqual(self.client.patch(url + "/" + memory["id"], json={"content": edited}, headers=self.headers).json["memory"]["content"], edited)
        self.assertEqual(self.client.post(url, json={"content": ""}, headers=self.headers).status_code, 400)
        self.assertEqual(self.client.post(url, json={"content": "private"}).status_code, 400)
        with patch.dict(os.environ, {"ENNOIC_FREE_MEMORY_CAPACITY": "3"}):
            self.assertEqual(self.client.post(url, json={"content": "A fourth independent note."}, headers=self.headers).status_code, 403)
            self.assertEqual(self.client.post(url, json={"content": notes[0]}, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.delete(url + "/" + memory["id"], headers=self.headers).status_code, 200)

    def test_old_schema_migration_preserves_rows_ids_owners_and_is_repeatable(self):
        account_store.remember(self.user["id"], "Gino", "wish happy birthday", "2 December")
        before = account_store.list_memories(self.user["id"])[0]
        with account_store.connection() as db:
            db.execute("ALTER TABLE memories DROP COLUMN content")
            db.execute("ALTER TABLE users DROP COLUMN nickname")
            db.execute("ALTER TABLE users DROP COLUMN nickname_pending")
        account_store.initialize()
        after = account_store.list_memories(self.user["id"])[0]
        self.assertEqual(after["id"], before["id"])
        for field in ("person", "object", "time"):
            self.assertEqual(after[field], before[field])
            self.assertIn(before[field], after["content"])
        self.assertFalse(account_store.get_user(self.user["id"])["nickname_pending"])
        self.assertEqual(account_store.list_memories(self.other["id"]), [])
        with account_store.connection() as db:
            db.execute("UPDATE memories SET content = NULL WHERE id = ?", (after["id"],))
        # An older worker can insert a legacy-only row during a rolling deploy.
        self.assertEqual(account_store.list_memories(self.user["id"])[0]["content"], after["content"])
        account_store.update_memory(self.user["id"], after["id"], {"content": "A manually corrected note."})
        account_store.initialize()
        self.assertEqual(account_store.list_memories(self.user["id"])[0]["content"], "A manually corrected note.")

    def test_chat_memory_dates_and_current_retrieval(self):
        fixed = datetime(2026, 11, 29, 23, 30, tzinfo=timezone.utc)
        class Clock:
            @staticmethod
            def now(zone): return fixed.astimezone(zone)
        with app.app.test_request_context(headers={"X-Ennoic-Timezone": "Asia/Kolkata"}), patch.object(calendar_context, "datetime", Clock):
            with patch("main.ask_cloud_model", return_value=json.dumps({"action": "remember", "content": "Hand Alex the keys tomorrow.", "memory_id": ""})) as provider:
                main.process_message_with_metadata("Remember to hand Alex the keys tomorrow.", user_id=self.user["id"], max_memories=40)
                self.assertIn("2026-11-30", provider.call_args.args[0])
            self.assertIn("2026-12-01", account_store.list_memories(self.user["id"])[0]["content"])
        with patch("main.ask_cloud_model", return_value=json.dumps({"action": "remember", "content": "I prefer concise responses.", "memory_id": ""})):
            main.process_message_with_metadata("Remember I prefer concise responses.", user_id=self.user["id"])
        with patch("main.maybe_handle_task_message", return_value=None), patch("main.ask_cloud_model", return_value={"content": "You prefer concise responses.", "finish_reason": "stop"}) as provider:
            main.process_message_with_metadata("How do I prefer answers?", user_id=self.user["id"])
            self.assertIn("I prefer concise responses.", provider.call_args.kwargs["additional_system_context"])
        self.assertEqual(len(account_store.list_memories(self.user["id"])), 2)

    def test_explicit_birthday_memory_is_not_changed_into_a_task(self):
        action = {"action": "remember", "content": "Wish Gino happy birthday on 2 December.", "memory_id": ""}
        with patch("main.maybe_handle_task_message") as tasks, patch("main.ask_cloud_model", return_value=json.dumps(action)):
            main.process_message_with_metadata("Remember to wish happy birthday to gino on 2 december", user_id=self.user["id"])
        tasks.assert_not_called()
        self.assertEqual(account_store.list_memories(self.user["id"])[0]["content"], action["content"])

    def test_nickname_onboarding_once_on_first_display_even_without_save(self):
        with account_store.connection() as db:
            db.execute("UPDATE users SET nickname_pending = 1 WHERE id = ?", (self.user["id"],))
        self.assertEqual(self.client.get("/").location, "/onboarding/nickname")
        page = self.client.get("/onboarding/nickname")
        self.assertEqual(page.status_code, 200)
        self.assertIn(b"Hi! What should we call you?", page.data)
        self.assertFalse(account_store.get_user(self.user["id"])["nickname_pending"])
        self.assertEqual(self.client.get("/onboarding/nickname").status_code, 302)
        self.assertEqual(self.client.get("/").status_code, 200)
        self.client.post("/auth/logout", headers=self.headers)
        self.log_in_client(self.client, account_store.get_user(self.user["id"]))
        self.assertEqual(self.client.get("/").status_code, 200)

    def test_nickname_settings_validation_safe_greeting_skip_and_existing_users(self):
        self.assertEqual(self.client.get("/onboarding/nickname").status_code, 302)
        url = "/api/account/nickname"
        for invalid in ("", "a" * 31, "bad\nname", 42):
            self.assertEqual(self.client.post(url, json={"nickname": invalid}, headers=self.headers).status_code, 400)
        for name in ("अनुकल्प", "Zoë 王", "<b>Ana</b>"):
            self.assertEqual(self.client.post(url, json={"nickname": name}, headers=self.headers).json["nickname"], name)
        html = self.client.get("/").data
        self.assertIn(b"&lt;b&gt;Ana&lt;/b&gt;", html)
        self.assertNotIn(b", notes.", html)
        self.assertEqual(account_store.get_user(self.other["id"])["nickname"], "")
        self.assertEqual(self.client.post(url, json={"skip": True}, headers=self.headers).status_code, 200)
        self.assertEqual(self.client.post(url, json={"nickname": "No CSRF"}).status_code, 400)

    def test_email_signup_verification_then_one_prompt_and_checkout_return(self):
        client = app.app.test_client()
        token = self.csrf_token(client)
        with patch("app._email_delivery_configured", return_value=True), patch("app._send_token_email"):
            self.assertEqual(client.post("/auth/register", data={"csrf_token": token, "email": "new-nick@example.com", "password": "correct-horse-battery-7"}).status_code, 202)
        user = account_store.get_user_by_email("new-nick@example.com")
        self.assertTrue(user["nickname_pending"])
        verification = app._create_email_token(user, "verify")
        self.assertEqual(client.get("/auth/verify/" + verification).status_code, 200)
        with client.session_transaction() as session: session["login_next"] = "/checkout"
        response = client.post("/auth/login", data={"email": user["email"], "password": "correct-horse-battery-7", "csrf_token": self.csrf_token(client)})
        self.assertEqual(response.location, "/onboarding/nickname")
        token = self.csrf_token(client, response.location)
        response = client.post("/api/account/nickname", json={"skip": True}, headers={"X-CSRFToken": token})
        self.assertEqual(response.json["next"], "/checkout")
        self.assertFalse(account_store.get_user(user["id"])["nickname_pending"])

    def test_google_signup_verified_and_only_new_account_gets_onboarding(self):
        class Token:
            def raise_for_status(self): pass
            def json(self): return {"id_token": "test-id-token"}
        client = app.app.test_client()
        with patch.dict(os.environ, {"ENNOIC_GOOGLE_CLIENT_ID": "test", "ENNOIC_GOOGLE_CLIENT_SECRET": "test"}), patch("app.requests.post", return_value=Token()), patch("google.oauth2.id_token.verify_oauth2_token", return_value={"nonce": "nonce", "email": "google-new@example.com", "email_verified": True}):
            for attempt in range(2):
                with client.session_transaction() as session:
                    session["google_oauth"] = {"state": "state", "nonce": "nonce", "verifier": "verifier"}
                response = client.get("/auth/google/callback?state=state&code=test")
                self.assertEqual(response.location, "/onboarding/nickname" if attempt == 0 else "/")
                if attempt == 0:
                    token = self.csrf_token(client, response.location)
                    client.post("/api/account/nickname", json={"nickname": "Google Friend"}, headers={"X-CSRFToken": token})
                    client.post("/auth/logout", headers={"X-CSRFToken": token})
        user = account_store.get_user_by_email("google-new@example.com")
        self.assertTrue(user["email_verified"])
        self.assertEqual(user["nickname"], "Google Friend")
