"""
tests/test_audit_log.py — Rigorous unit tests for multi-page storage & tamper-evident audit logging.
"""

import os
import sys
import tempfile
from pathlib import Path

# Add project root to sys.path
sys.path.insert(0, str(Path(__file__).parent.parent))

import pytest
from db_audit import (
    init_audit_db,
    record_audit_log,
    get_audit_history,
    compute_grade_slip_sha256,
    register_paper_page,
    get_paper_pages,
    backfill_legacy_papers,
    get_db_connection
)

@pytest.fixture
def temp_db():
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    init_audit_db(path)
    yield path
    try:
        import gc
        gc.collect()
        if os.path.exists(path):
            os.remove(path)
    except Exception:
        pass

def test_audit_table_initialization(temp_db):
    """Verify that tables and indexes are created properly."""
    with get_db_connection(temp_db) as conn:
        tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]
        assert "paper_pages" in tables
        assert "grading_audit_log" in tables

def test_record_audit_log_and_history(temp_db):
    """Verify audit log insertion, SHA-256 hash computation, and history retrieval."""
    entry1 = record_audit_log(
        job_id="test_paper_001",
        student_reg="1MS22CS045",
        question_id="Q1",
        old_score=2.0,
        new_score=4.5,
        evaluator_name="Prof. Sharma",
        reason="Partial credit for quicksort partition logic",
        db_path=temp_db
    )
    assert entry1["log_id"] is not None
    assert len(entry1["sha256_hash"]) == 64

    entry2 = record_audit_log(
        job_id="test_paper_001",
        student_reg="1MS22CS045",
        question_id="Q2",
        old_score=1.0,
        new_score=3.0,
        evaluator_name="Prof. Sharma",
        reason="Re-checked recurrence relation proof",
        db_path=temp_db
    )

    history = get_audit_history("test_paper_001", db_path=temp_db)
    assert len(history) == 2
    # Verify latest is first
    assert history[0]["question_id"] == "Q2"
    assert history[0]["new_score"] == 3.0
    assert history[1]["question_id"] == "Q1"
    assert history[1]["new_score"] == 4.5

def test_cryptographic_fingerprint_tamper_detection():
    """Verify that any tampering with student registration, total marks, or question scores alters hash."""
    q_grades = [
        {"question_id": "Q1", "marks_awarded": 4.5, "max_marks": 5.0},
        {"question_id": "Q2", "marks_awarded": 3.0, "max_marks": 5.0}
    ]
    hash_original = compute_grade_slip_sha256("job123", "1MS22CS045", 7.5, 10.0, q_grades)
    assert len(hash_original) == 64

    # Identical call produces identical deterministic hash
    hash_recomputed = compute_grade_slip_sha256("job123", "1MS22CS045", 7.5, 10.0, q_grades)
    assert hash_original == hash_recomputed

    # Tampering with marks
    hash_tampered_marks = compute_grade_slip_sha256("job123", "1MS22CS045", 8.0, 10.0, q_grades)
    assert hash_tampered_marks != hash_original

    # Tampering with student registration
    hash_tampered_reg = compute_grade_slip_sha256("job123", "1MS22CS999", 7.5, 10.0, q_grades)
    assert hash_tampered_reg != hash_original

    # Tampering with question breakdown
    q_grades_tampered = [
        {"question_id": "Q1", "marks_awarded": 5.0, "max_marks": 5.0},
        {"question_id": "Q2", "marks_awarded": 2.5, "max_marks": 5.0}
    ]
    hash_tampered_breakdown = compute_grade_slip_sha256("job123", "1MS22CS045", 7.5, 10.0, q_grades_tampered)
    assert hash_tampered_breakdown != hash_original

def test_multi_page_registration_and_retrieval(temp_db):
    """Verify multi-page booklet registration and sequential ordering."""
    register_paper_page("booklet_777", 2, "uploads/booklet_777_p2.jpg", width=1920, height=1080, db_path=temp_db)
    register_paper_page("booklet_777", 1, "uploads/booklet_777_p1.jpg", width=1920, height=1080, db_path=temp_db)
    register_paper_page("booklet_777", 3, "uploads/booklet_777_p3.jpg", width=1920, height=1080, db_path=temp_db)

    pages = get_paper_pages("booklet_777", db_path=temp_db)
    assert len(pages) == 3
    assert [p["page_num"] for p in pages] == [1, 2, 3]
    assert pages[0]["image_path"] == "uploads/booklet_777_p1.jpg"
