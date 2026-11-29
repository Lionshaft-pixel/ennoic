"""Run account-isolation/title-CAS checks on an explicitly named disposable branch.

Set ENNOIC_QA_DATABASE_URL and ENNOIC_QA_DATABASE_HOST for a schema-only branch.
Never falls back to .env or production. No connection strings are printed.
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
    if not host or not url or urlsplit(url).hostname != host:
        raise SystemExit("Set the QA connection and its explicitly verified branch host.")
    import dotenv
    dotenv.load_dotenv = lambda *a, **k: False
    for key in list(os.environ):
        if key.startswith(("ENNOIC_", "GOOGLE_", "GROQ_", "PADDLE_", "RAZORPAY_", "SMTP_", "RESEND_")) or key in {"DATABASE_URL", "DISCORD_WEBHOOK_URL"}:
            os.environ.pop(key, None)
    os.environ["DATABASE_URL"] = url
    os.environ["ENNOIC_SECRET_KEY"] = "isolated-postgres-dashboard-smoke-secret"
    import account_store
    import task_store
    account_store.initialize()
    suffix = uuid4().hex
    alice = account_store.create_user(f"qa-{suffix}@example.com", "isolated-postgres-only-password")
    bob = account_store.create_user(f"other-{suffix}@example.com", "isolated-postgres-only-password")
    account_store.remember(alice["id"], "Alex", "keys", "Monday")
    memory = account_store.list_memories(alice["id"])[0]
    assert account_store.update_memory(bob["id"], memory["id"], {"object": "stolen"}) is None
    edited = account_store.update_memory(alice["id"], memory["id"], {"object": "Violet. Keep every detail, including punctuation.", "time": "Tuesday"})
    assert edited["object"].endswith("punctuation.")
    assert not account_store.delete_memory(bob["id"], memory["id"])
    assert account_store.delete_memory(alice["id"], memory["id"])
    conversation = account_store.create_conversation(alice["id"], suffix, "Fallback")
    turn = account_store.append_conversation_turn(alice["id"], suffix, "Hello", [], {"role": "assistant", "text": "Hello"})
    assert turn["_title_eligible"]
    claimed = account_store.claim_conversation_title(alice["id"], suffix, turn["title"], turn["updated_at"])
    assert claimed
    assert account_store.claim_conversation_title(alice["id"], suffix, turn["title"], turn["updated_at"]) is None
    account_store.update_conversation(alice["id"], suffix, title="Manual title")
    assert not account_store.finish_conversation_title(alice["id"], suffix, "Fallback", claimed, "Late AI title")
    assert account_store.get_conversation(alice["id"], suffix)["title"] == "Manual title"
    parent = task_store.create_task({"title": "Parent"}, user_id=alice["id"])
    task_store.create_tasks([{"title": "Child"}], parent_task_id=parent["id"], user_id=alice["id"])
    assert not task_store.list_tasks(user_id=bob["id"])
    task_store.delete_task(parent["id"], user_id=alice["id"])
    assert not task_store.list_tasks(user_id=alice["id"])
    print("PostgreSQL schema initialization, memory edits/deletion/ownership, first-turn eligibility, title CAS/manual rename, and cascading task deletion passed.")
    import database
    if database._postgres_pool:
        database._postgres_pool.close()


if __name__ == "__main__":
    main()
