"""Verify upgrade from the production schema using synthetic data on a QA branch.

Explicit QA URL and exact host are required. Never reads .env or production data.
"""
import os
from pathlib import Path
import sys
from urllib.parse import urlsplit
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    url = os.environ.get("ENNOIC_QA_DATABASE_URL", "")
    host = os.environ.get("ENNOIC_QA_DATABASE_HOST", "")
    if not url or not host or urlsplit(url).hostname != host or "-pooler" in host:
        raise SystemExit("An explicitly verified direct QA branch connection is required.")
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "GROQ_", "GOOGLE_", "SMTP_", "RESEND_", "PADDLE_", "RAZORPAY_")) or key in {"DATABASE_URL", "DISCORD_WEBHOOK_URL"}:
            os.environ.pop(key, None)
    os.environ["DATABASE_URL"] = url
    import account_store as store
    import database
    try:
        suffix = uuid4().hex
        old_id = "legacy-" + suffix
        memory_id = "legacy-memory-" + suffix
        with store.connection() as db:
            # Parent schema is copied without data. Seed old-format rows before upgrade.
            assert db.execute("SELECT COUNT(*) AS count FROM users").fetchone()["count"] == 0
            db.execute("INSERT INTO users (id, email, password_hash, created_at) VALUES (?, ?, ?, ?)", (old_id, suffix + "@example.com", "synthetic-only", store._now()))
            db.execute("INSERT INTO memories (id, user_id, person, object, time, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)", (memory_id, old_id, "Gino", "birthday: keep every detail, including punctuation!", "2 December", store._now(), store._now()))
            db.execute("INSERT INTO memories (id, user_id, person, object, time, created_at, updated_at) VALUES (?, NULL, ?, ?, ?, ?, ?)", ("unassigned-" + suffix, "Alex", "keys", "tomorrow", store._now(), store._now()))
        store.initialize()
        old = store.get_user(old_id)
        assert old["nickname"] == "" and not old["nickname_pending"]
        memory = store.list_memories(old_id)[0]
        assert memory["id"] == memory_id
        assert memory["content"] == "Gino · birthday: keep every detail, including punctuation! · 2 December"
        assert memory["object"] == "birthday: keep every detail, including punctuation!"
        with store.connection() as db:
            assert db.execute("SELECT content FROM memories WHERE user_id IS NULL").fetchone()["content"] == "Alex · keys · tomorrow"
        newcomer = store.create_user("new-" + suffix + "@example.com", "postgres-test-password", nickname_pending=True)
        assert newcomer["nickname_pending"]
        assert not store.claim_nickname_onboarding(newcomer["id"])
        store.verify_email(newcomer["id"])
        assert store.claim_nickname_onboarding(newcomer["id"])
        assert not store.claim_nickname_onboarding(newcomer["id"])
        assert store.save_nickname(newcomer["id"], "Zoë 王") == "Zoë 王"
        note, created = store.create_memory(newcomer["id"], "I prefer dark mode and concise replies.", max_memories=1)
        assert created
        assert store.create_memory(newcomer["id"], note["content"], max_memories=1)[1] is False
        try:
            store.create_memory(newcomer["id"], "A separate note.", max_memories=1)
            raise AssertionError("Capacity not enforced")
        except store.MemoryCapacityReached:
            pass
        assert store.update_memory(old_id, note["id"], {"content": "stolen"}) is None
        assert not store.delete_memory(old_id, note["id"])
        store.update_memory(newcomer["id"], note["id"], {"content": "I prefer detailed replies with Python examples."})
        store.initialize()
        assert store.list_memories(newcomer["id"])[0]["content"] == "I prefer detailed replies with Python examples."
        assert len(store.list_memories(old_id)) == 1
        assert store.delete_memory(newcomer["id"], note["id"])
        print("PASS PostgreSQL old-schema upgrade, lossless legacy rows, unassigned ownership, repeat initialization, free-text CRUD, isolation, limits/duplicate handling, Unicode nickname, verified one-time onboarding.")
    finally:
        if database._postgres_pool:
            database._postgres_pool.close()


if __name__ == "__main__":
    main()
