"""
Migration runner for the StagedBatchManager schema.

Reads plain SQL migration files from the migrations/ directory, applies
pending ones in numeric order (by filename prefix), and records each
applied version in the schema_versions table.

Limitations:
  * SQLite DDL auto-commits, so a migration that fails partway through
    cannot be rolled back. The exception is raised to the caller; no
    partial-application rollback is attempted. Documented here per the
    migration-system requirements.
"""
from __future__ import annotations

import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).resolve().parent


def _migration_files():
    """Return migration SQL files sorted by numeric filename prefix."""
    found = []
    for path in MIGRATIONS_DIR.glob("*.sql"):
        prefix = path.name.split("_", 1)[0]
        if prefix.isdigit():
            found.append((int(prefix), path))
    found.sort(key=lambda item: item[0])
    return [path for _, path in found]


def ensure_schema(conn: sqlite3.Connection) -> None:
    """Ensure schema_versions exists and apply any pending migrations."""
    # The version table must exist before we can track applied migrations.
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS schema_versions (
            version TEXT PRIMARY KEY,
            applied_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        """
    )
    conn.commit()

    applied = {row[0] for row in conn.execute("SELECT version FROM schema_versions")}

    for path in _migration_files():
        version = path.stem  # e.g. "001_initial"
        if version in applied:
            continue
        sql = path.read_text(encoding="utf-8")
        conn.executescript(sql)
        conn.execute(
            "INSERT INTO schema_versions (version) VALUES (?)",
            (version,),
        )
        conn.commit()
