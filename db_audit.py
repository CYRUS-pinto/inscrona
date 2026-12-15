"""
db_audit.py — Multi-Page Storage, Tamper-Evident Audit Logging & Cryptographic Grade Stamp Engine.

Engineering Standards:
- Production-grade schema migrations (SQLite WAL mode).
- Immutable changelog recording every grade alteration.
- Cryptographic SHA-256 tamper-evident verification stamp for Grade Slips.
- 100% backwards-compatible backfill for existing exam records.
"""

import os
import json
import sqlite3
import hashlib
import hmac
import time
from pathlib import Path
from typing import Dict, List, Optional, Any, Tuple

DEFAULT_DB_PATH = "database.db"

def get_db_connection(db_path: Optional[str] = None) -> sqlite3.Connection:
    """Return a thread-safe connection to the SQLite database with WAL mode."""
    resolved = db_path or DEFAULT_DB_PATH
    conn = sqlite3.connect(resolved, timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn

def init_audit_db(db_path: Optional[str] = None) -> None:
    """Initialize audit tables and multi-page indexing structures."""
    with get_db_connection(db_path) as conn:
        # Multi-page storage table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS paper_pages (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                page_num INTEGER NOT NULL,
                image_path TEXT NOT NULL,
                thumbnail_path TEXT,
                width INTEGER,
                height INTEGER,
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(job_id, page_num)
            );
        """)
        conn.execute("CREATE INDEX IF NOT EXISTS idx_paper_pages_job ON paper_pages(job_id);")

        # Immutable evaluation audit log table
        conn.execute("""
            CREATE TABLE IF NOT EXISTS grading_audit_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                job_id TEXT NOT NULL,
                student_reg TEXT,
                question_id TEXT,
                old_score REAL,
                new_score REAL,
                evaluator_name TEXT DEFAULT 'Faculty Evaluator',
                reason TEXT,
                timestamp REAL NOT NULL,
                sha256_hash TEXT NOT NULL,
                prev_hash TEXT DEFAULT 'GENESIS'
            );
        """)
        cols = {row[1] for row in conn.execute("PRAGMA table_info(grading_audit_log)").fetchall()}
        if "prev_hash" not in cols:
            conn.execute("ALTER TABLE grading_audit_log ADD COLUMN prev_hash TEXT DEFAULT 'GENESIS';")
        conn.execute("CREATE INDEX IF NOT EXISTS idx_audit_log_job ON grading_audit_log(job_id);")
        conn.commit()

def compute_grade_slip_sha256(
    job_id: str,
    student_reg: Optional[str],
    total_marks: float,
    max_marks: float,
    question_grades: Optional[List[Dict[str, Any]]] = None,
    salt: str = "INSCROMA_VERIFIED_EXAM_2026"
) -> str:
    """
    Generate an immutable, cryptographic HMAC-SHA256 fingerprint of student marks.
    Keyed by INSCRONA_HMAC_SECRET env var (with local dev fallback when unset).
    Any tampering with total marks, student registration, or question scores
    immediately invalidates the verification hash on printed Grade Slips.
    """
    q_str_parts = []
    if question_grades:
        for q in sorted(question_grades, key=lambda x: str(x.get("question_id", ""))):
            qid = str(q.get("question_id", ""))
            qm = float(q.get("marks_awarded", q.get("marks", 0)) or 0)
            qx = float(q.get("max_marks", 0) or 0)
            q_str_parts.append(f"{qid}:{qm:.1f}/{qx:.1f}")
    q_str = ";".join(q_str_parts)

    secret_key = os.getenv("INSCRONA_HMAC_SECRET") or salt
    payload = f"{job_id}|{student_reg or ''}|{total_marks:.2f}|{max_marks:.2f}|{q_str}"
    return hmac.new(
        secret_key.encode("utf-8"),
        payload.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()

def _compute_audit_event_hash(
    prev_hash: str,
    job_id: str,
    question_id: str,
    old_score: Optional[float],
    new_score: Optional[float],
    evaluator_name: str,
    reason: str,
    ts: float,
) -> str:
    """Compute HMAC-SHA256 hash chaining this audit row to prev_hash."""
    secret_key = os.getenv("INSCRONA_HMAC_SECRET") or "INSCROMA_VERIFIED_EXAM_2026"
    event_str = f"{prev_hash}|{job_id}|{question_id}|{old_score}|{new_score}|{evaluator_name}|{reason}|{ts:.6f}"
    return hmac.new(
        secret_key.encode("utf-8"),
        event_str.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def record_audit_log(
    job_id: str,
    student_reg: Optional[str],
    question_id: Optional[str],
    old_score: Optional[float],
    new_score: Optional[float],
    evaluator_name: str = "Faculty Evaluator",
    reason: str = "Manual score override",
    db_path: Optional[str] = None
) -> Dict[str, Any]:
    """
    Record an immutable, hash-chained modification record into grading_audit_log.
    Each entry chains prev_hash -> sha256_hash so historical tampering breaks the chain.
    """
    ts = round(time.time(), 6)
    qid = question_id or "TOTAL"

    with get_db_connection(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(grading_audit_log)").fetchall()}
        if "prev_hash" not in cols:
            conn.execute("ALTER TABLE grading_audit_log ADD COLUMN prev_hash TEXT DEFAULT 'GENESIS';")
        prev_row = conn.execute(
            "SELECT sha256_hash FROM grading_audit_log WHERE job_id = ? ORDER BY id DESC LIMIT 1",
            (job_id,),
        ).fetchone()
        prev_hash = prev_row["sha256_hash"] if prev_row else "GENESIS"
        event_hash = _compute_audit_event_hash(
            prev_hash, job_id, qid, old_score, new_score, evaluator_name, reason, ts
        )
        cur = conn.execute("""
            INSERT INTO grading_audit_log (
                job_id, student_reg, question_id, old_score, new_score,
                evaluator_name, reason, timestamp, sha256_hash, prev_hash
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """, (
            job_id,
            student_reg,
            qid,
            old_score,
            new_score,
            evaluator_name,
            reason,
            ts,
            event_hash,
            prev_hash,
        ))
        conn.commit()
        log_id = cur.lastrowid

    return {
        "log_id": log_id,
        "job_id": job_id,
        "student_reg": student_reg,
        "question_id": qid,
        "old_score": old_score,
        "new_score": new_score,
        "evaluator_name": evaluator_name,
        "reason": reason,
        "timestamp": ts,
        "prev_hash": prev_hash,
        "sha256_hash": event_hash,
    }


def verify_audit_chain(job_id: str, db_path: Optional[str] = None) -> Dict[str, Any]:
    """Verify hash-chain integrity across all grading_audit_log entries for job_id."""
    with get_db_connection(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(grading_audit_log)").fetchall()}
        if "prev_hash" not in cols:
            return {"job_id": job_id, "valid": True, "checked_entries": 0, "broken_at_id": None}
        rows = conn.execute("""
            SELECT id, job_id, question_id, old_score, new_score,
                   evaluator_name, reason, timestamp, sha256_hash, prev_hash
            FROM grading_audit_log
            WHERE job_id = ?
            ORDER BY id ASC
        """, (job_id,)).fetchall()

    expected_prev = "GENESIS"
    for row in rows:
        row_prev = row["prev_hash"] or "GENESIS"
        if row_prev != expected_prev:
            return {
                "job_id": job_id,
                "valid": False,
                "checked_entries": len(rows),
                "broken_at_id": row["id"],
            }
        recomputed = _compute_audit_event_hash(
            row_prev,
            row["job_id"],
            row["question_id"] or "TOTAL",
            row["old_score"],
            row["new_score"],
            row["evaluator_name"] or "Faculty Evaluator",
            row["reason"] or "",
            float(row["timestamp"]),
        )
        if not hmac.compare_digest(str(row["sha256_hash"]), recomputed):
            return {
                "job_id": job_id,
                "valid": False,
                "checked_entries": len(rows),
                "broken_at_id": row["id"],
            }
        expected_prev = row["sha256_hash"]

    return {
        "job_id": job_id,
        "valid": True,
        "checked_entries": len(rows),
        "broken_at_id": None,
    }

def get_audit_history(job_id: str, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Retrieve full revision history for a student exam paper."""
    with get_db_connection(db_path) as conn:
        rows = conn.execute("""
            SELECT id, job_id, student_reg, question_id, old_score, new_score,
                   evaluator_name, reason, timestamp, sha256_hash
            FROM grading_audit_log
            WHERE job_id = ?
            ORDER BY timestamp DESC
        """, (job_id,)).fetchall()

    return [dict(r) for r in rows]

def register_paper_page(
    job_id: str,
    page_num: int,
    image_path: str,
    thumbnail_path: Optional[str] = None,
    width: Optional[int] = None,
    height: Optional[int] = None,
    db_path: Optional[str] = None
) -> None:
    """Register or update a page in the paper_pages table."""
    with get_db_connection(db_path) as conn:
        conn.execute("""
            INSERT INTO paper_pages (job_id, page_num, image_path, thumbnail_path, width, height)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(job_id, page_num) DO UPDATE SET
                image_path = excluded.image_path,
                thumbnail_path = excluded.thumbnail_path,
                width = excluded.width,
                height = excluded.height
        """, (job_id, page_num, image_path, thumbnail_path, width, height))
        conn.commit()

def get_paper_pages(job_id: str, db_path: Optional[str] = None) -> List[Dict[str, Any]]:
    """Get all registered pages for a specific paper job."""
    with get_db_connection(db_path) as conn:
        rows = conn.execute("""
            SELECT page_num, image_path, thumbnail_path, width, height, created_at
            FROM paper_pages
            WHERE job_id = ?
            ORDER BY page_num ASC
        """, (job_id,)).fetchall()

    return [dict(r) for r in rows]

def backfill_legacy_papers(
    results_dir: str = "results",
    uploads_dir: str = "uploads",
    db_path: Optional[str] = None
) -> int:
    """
    Ensure all existing single-page results have Page 1 indexed in paper_pages.
    Guarantees seamless zero-downtime backwards compatibility.
    """
    init_audit_db(db_path)
    res_path = Path(results_dir)
    up_path = Path(uploads_dir)
    if not res_path.exists():
        return 0

    backfilled_count = 0
    with get_db_connection(db_path) as conn:
        for json_file in res_path.glob("*_grade.json"):
            job_id = json_file.stem.replace("_grade", "")
            # Check if already present
            existing = conn.execute("SELECT id FROM paper_pages WHERE job_id = ?", (job_id,)).fetchone()
            if existing:
                continue

            # Find matching image
            img_file = None
            for ext in (".jpg", ".jpeg", ".png", ".webp"):
                candidate = up_path / f"{job_id}{ext}"
                if candidate.exists():
                    img_file = str(candidate)
                    break

            if not img_file:
                # Check if JSON has real job_id or filename
                try:
                    data = json.loads(json_file.read_text(encoding="utf-8"))
                    actual_id = data.get("job_id")
                    if actual_id:
                        for ext in (".jpg", ".jpeg", ".png", ".webp"):
                            candidate = up_path / f"{actual_id}{ext}"
                            if candidate.exists():
                                img_file = str(candidate)
                                break
                except Exception:
                    pass

            if img_file:
                conn.execute("""
                    INSERT OR IGNORE INTO paper_pages (job_id, page_num, image_path)
                    VALUES (?, 1, ?)
                """, (job_id, img_file))
                backfilled_count += 1

        conn.commit()

    return backfilled_count
