"""Explicit PostgreSQL snapshot backup and restored-copy verification. No .env IO.

Credentials JSON is private and must contain url and host. Never restores data or
chooses a production database implicitly. Verify only a separately restored copy.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict


def connection_file(path, expected_host):
    value = json.loads(path.read_text(encoding="utf-8"))
    parameters = conninfo_to_dict(value["url"])
    if parameters.get("host") != expected_host or value["host"] != expected_host:
        raise ValueError("Explicit target host mismatch")
    if "-pooler" in expected_host:
        raise ValueError("Use an explicitly verified direct connection")
    return value["url"], parameters


def process_environment(parameters):
    environment = {k: v for k, v in os.environ.items() if not k.startswith("PG")}
    names = {"host": "PGHOST", "port": "PGPORT", "dbname": "PGDATABASE",
             "user": "PGUSER", "password": "PGPASSWORD", "sslmode": "PGSSLMODE",
             "channel_binding": "PGCHANNELBINDING", "sslrootcert": "PGSSLROOTCERT",
             "connect_timeout": "PGCONNECT_TIMEOUT"}
    if set(parameters) - names.keys():
        raise ValueError("Unreviewed connection parameters")
    environment.update({names[k]: str(v) for k, v in parameters.items()})
    environment["PGCONNECT_TIMEOUT"] = "15"
    return environment


def table_digests(db):
    tables = db.execute("SELECT schemaname,tablename FROM pg_tables WHERE "
                        "schemaname NOT LIKE 'pg_%' AND schemaname<>'information_schema' "
                        "ORDER BY schemaname,tablename").fetchall()
    result = []
    for schema, table in tables:
        digest, count = hashlib.sha256(), 0
        query = sql.SQL("SELECT row_to_json(t)::text FROM {}.{} t ORDER BY row_to_json(t)::text COLLATE \"C\"").format(sql.Identifier(schema), sql.Identifier(table))
        with db.cursor(name="reminder_backup_rows") as rows:
            rows.execute(query)
            for (value,) in rows:
                encoded = value.encode("utf-8")
                digest.update(len(encoded).to_bytes(8, "big")); digest.update(encoded)
                count += 1
        result.append({"schema": schema, "table": table, "rows": count, "sha256": digest.hexdigest()})
    return result


def file_digest(path):
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["backup", "verify-restored"])
    parser.add_argument("--credentials-file", required=True, type=Path)
    parser.add_argument("--expected-host", required=True)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--pg-bin", required=True, type=Path)
    args = parser.parse_args()
    url, parameters = connection_file(args.credentials_file, args.expected_host)
    archive = args.archive.resolve()
    manifest_file = archive.with_suffix(archive.suffix + ".manifest.json")
    suffix = ".exe" if os.name == "nt" else ""
    if args.command == "backup":
        if archive.exists() or manifest_file.exists():
            raise ValueError("Refusing to overwrite a backup or manifest")
        if not archive.parent.is_dir():
            raise ValueError("Create a private backup directory first")
        with psycopg.connect(url, connect_timeout=15) as db:
            db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout='120s'")
            snapshot = db.execute("SELECT pg_export_snapshot()").fetchone()[0]
            tables = table_digests(db)
            result = subprocess.run([str(args.pg_bin / ("pg_dump" + suffix)),
                "--format=custom", "--snapshot=" + snapshot, "--file=" + str(archive)],
                env=process_environment(parameters), capture_output=True, timeout=300)
            if result.returncode:
                raise RuntimeError("pg_dump failed; partial file retained, no verified manifest written")
        # Validate archive structure before recording a successful backup.
        result = subprocess.run([str(args.pg_bin / ("pg_restore" + suffix)), "--list", str(archive)], capture_output=True, timeout=30)
        if result.returncode:
            raise RuntimeError("Archive listing failed")
        manifest = {"created_at": datetime.now(timezone.utc).isoformat(),
                    "source_host": args.expected_host, "bytes": archive.stat().st_size,
                    "sha256": file_digest(archive), "tables": tables, "restore_verified": False}
        manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(json.dumps({"backup": str(archive), "tables": len(tables),
                          "bytes": manifest["bytes"], "sha256": manifest["sha256"],
                          "restore_verified": False}))
    else:
        manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
        if args.expected_host == manifest["source_host"]:
            raise ValueError("Verification must use a separately restored copy, never the source host")
        if file_digest(archive) != manifest["sha256"]:
            raise ValueError("Backup checksum mismatch")
        with psycopg.connect(url, connect_timeout=15) as db:
            db.execute("BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY")
            db.execute("SET LOCAL statement_timeout='120s'")
            tables = table_digests(db)
        if tables != manifest["tables"]:
            raise ValueError("Restored table counts or complete row digests differ")
        manifest["restore_verified"] = True
        manifest["restore_verified_at"] = datetime.now(timezone.utc).isoformat()
        manifest_file.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        print(json.dumps({"restore_verified": True, "tables": len(tables),
                          "sha256": manifest["sha256"]}))


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        # Connection strings, row contents and provider errors must stay private.
        print("Backup operation failed: " + type(error).__name__ + ". No production restore attempted.", file=sys.stderr)
        sys.exit(1)
