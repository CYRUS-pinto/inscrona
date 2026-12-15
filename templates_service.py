"""Exam Templates CRUD service backed by local SQLite (WAL mode via db_audit)."""

import time
import uuid
from typing import Any, Dict, List, Optional

import db_audit

_CREATE_TEMPLATES_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS exam_templates (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    subject TEXT,
    rubric TEXT,
    choice_rule TEXT,
    expected_questions INTEGER,
    max_marks REAL NOT NULL,
    created_at REAL NOT NULL,
    set_label TEXT
)
"""


def _row_to_dict(row: Any) -> Dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "subject": row["subject"] or "",
        "rubric": row["rubric"] or "",
        "choice_rule": row["choice_rule"],
        "expected_questions": row["expected_questions"],
        "max_marks": float(row["max_marks"]),
        "created_at": float(row["created_at"]),
        "set_label": row["set_label"],
    }


def init_templates_table(db_path: Optional[str] = None) -> None:
    """Ensure the exam_templates table exists in the target SQLite database."""
    conn = db_audit.get_db_connection(db_path)
    try:
        conn.execute(_CREATE_TEMPLATES_TABLE_SQL)
        # Idempotent migration
        cols = [c[1] for c in conn.execute("PRAGMA table_info(exam_templates)").fetchall()]
        if "set_label" not in cols:
            conn.execute("ALTER TABLE exam_templates ADD COLUMN set_label TEXT")
        conn.commit()
    finally:
        conn.close()


def create_template(
    name: str,
    subject: str = "",
    rubric: str = "",
    choice_rule: Optional[str] = None,
    expected_questions: Optional[int] = None,
    max_marks: float = 0.0,
    set_label: Optional[str] = None,
    db_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Create and persist a reusable exam template."""
    clean_name = (name or "").strip()
    if not clean_name:
        raise ValueError("Template name must not be empty")
    if max_marks is None or float(max_marks) <= 0:
        raise ValueError("max_marks must be greater than 0")

    init_templates_table(db_path)
    template_id = f"tpl_{uuid.uuid4().hex[:12]}"
    created_at = time.time()
    clean_subject = (subject or "").strip()
    clean_rubric = rubric or ""
    clean_choice = choice_rule.strip() if isinstance(choice_rule, str) and choice_rule.strip() else None
    clean_set = set_label.strip().upper() if isinstance(set_label, str) and set_label.strip() else None

    conn = db_audit.get_db_connection(db_path)
    try:
        conn.execute(
            """
            INSERT INTO exam_templates
                (id, name, subject, rubric, choice_rule, expected_questions, max_marks, created_at, set_label)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                template_id,
                clean_name,
                clean_subject,
                clean_rubric,
                clean_choice,
                expected_questions,
                float(max_marks),
                created_at,
                clean_set,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    return {
        "id": template_id,
        "name": clean_name,
        "subject": clean_subject,
        "rubric": clean_rubric,
        "choice_rule": clean_choice,
        "expected_questions": expected_questions,
        "max_marks": float(max_marks),
        "created_at": created_at,
        "set_label": clean_set,
    }


def list_templates(
    subject: Optional[str] = None,
    set_label: Optional[str] = None,
    db_path: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """List exam templates, filtered by subject and/or set_label (case-insensitive)."""
    init_templates_table(db_path)
    conn = db_audit.get_db_connection(db_path)
    try:
        query = """
            SELECT id, name, subject, rubric, choice_rule, expected_questions, max_marks, created_at, set_label
            FROM exam_templates
        """
        filters = []
        params = []
        
        if subject and subject.strip():
            filters.append("LOWER(subject) = LOWER(?)")
            params.append(subject.strip())
        if set_label and set_label.strip():
            filters.append("LOWER(set_label) = LOWER(?)")
            params.append(set_label.strip())
            
        if filters:
            query += " WHERE " + " AND ".join(filters)
        query += " ORDER BY created_at DESC"
        
        rows = conn.execute(query, params).fetchall()
        return [_row_to_dict(r) for r in rows]
    finally:
        conn.close()


def get_template(
    template_id: str,
    db_path: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Fetch a single exam template by ID, or None if not found."""
    init_templates_table(db_path)
    conn = db_audit.get_db_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT id, name, subject, rubric, choice_rule, expected_questions, max_marks, created_at, set_label
            FROM exam_templates
            WHERE id = ?
            """,
            (template_id,),
        ).fetchone()
        return _row_to_dict(row) if row is not None else None
    finally:
        conn.close()


def delete_template(
    template_id: str,
    db_path: Optional[str] = None,
) -> bool:
    """Delete an exam template by ID. Returns True if a row was deleted."""
    init_templates_table(db_path)
    conn = db_audit.get_db_connection(db_path)
    try:
        cur = conn.execute("DELETE FROM exam_templates WHERE id = ?", (template_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()
