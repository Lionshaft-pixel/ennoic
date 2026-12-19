"""Explicit additive migration; never called by request handlers or app startup."""
from pathlib import Path
import hashlib
import database

VERSION = "002_reminders"


def apply(version=VERSION):
    if version not in {VERSION, "003_reminder_public"}:
        raise ValueError("Unknown migration.")
    dialect = "postgres" if database.uses_postgres() else "sqlite"
    path = Path(__file__).resolve().parent.parent / "migrations" / f"{version}.{dialect}.sql"
    source = path.read_text(encoding="utf-8")
    checksum = hashlib.sha256(source.encode()).hexdigest()
    with database.connection() as db:
        db.execute("BEGIN IMMEDIATE")
        if database.uses_postgres():
            # Fail rather than waiting indefinitely behind live task writes.
            db.execute("SET LOCAL lock_timeout='5s'")
            db.execute("SET LOCAL statement_timeout='120s'")
            db.execute("SELECT pg_advisory_xact_lock(346884730)")
        db.execute("CREATE TABLE IF NOT EXISTS reminder_schema (version TEXT PRIMARY KEY, checksum TEXT NOT NULL)")
        previous = db.execute("SELECT checksum FROM reminder_schema WHERE version=?", (version,)).fetchone()
        if previous:
            if previous["checksum"] != checksum:
                raise RuntimeError("Reminder migration checksum changed; refusing drift.")
            return False
        for statement in source.split("-- next-statement"):
            if statement.strip():
                db.execute(statement)
        db.execute("INSERT INTO reminder_schema(version,checksum) VALUES(?,?)", (version, checksum))
    return True
