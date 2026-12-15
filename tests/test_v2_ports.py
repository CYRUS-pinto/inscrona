"""Failing-first contract tests for Track 1 high-value teacher-first features:
1. Hash-chained tamper-evident audit log (prev_hash + verify_audit_chain + endpoint)
2. Calibrated 3-tier confidence bands (>=0.85 high, 0.70-0.84 medium/review, <0.70 low/hard-flag)
3. Missing-question (M < N) zeroing + over-attempt (M > N) best-N exclusion in apply_choice_rule
4. Pre-OCR image quality check (blur & darkness detection) in blocks.py
5. Answer key sanity check before batch/single grading
"""

import io
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient
from PIL import Image, ImageDraw

import blocks
import db_audit
import main
from tests.conftest import SEEDED_JOB_ID

client = TestClient(main.app)


def test_audit_log_hash_chain_and_tamper_detection():
    """Each audit log row must chain prev_hash; mutating any row must break verify_audit_chain."""
    e1 = db_audit.record_audit_log(
        job_id="chain_job_1",
        student_reg="1MS22CS010",
        question_id="Q1",
        old_score=5.0,
        new_score=7.0,
        reason="First adjustment",
        db_path=main.DB_PATH,
    )
    e2 = db_audit.record_audit_log(
        job_id="chain_job_1",
        student_reg="1MS22CS010",
        question_id="Q2",
        old_score=4.0,
        new_score=6.0,
        reason="Second adjustment",
        db_path=main.DB_PATH,
    )
    assert e1["prev_hash"] == "GENESIS"
    assert e2["prev_hash"] == e1["sha256_hash"]

    # Valid chain via API
    resp = client.get("/results/chain_job_1/audit-log/verify-chain")
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is True
    assert body["checked_entries"] == 2
    assert body["broken_at_id"] is None

    # Tamper with row 1 directly in SQLite -> chain MUST report invalid
    with sqlite3.connect(main.DB_PATH) as conn:
        conn.execute(
            "UPDATE grading_audit_log SET new_score = 10.0 WHERE id = ?",
            (e1["log_id"],),
        )
        conn.commit()

    resp2 = client.get("/results/chain_job_1/audit-log/verify-chain")
    assert resp2.status_code == 200
    body2 = resp2.json()
    assert body2["valid"] is False
    assert body2["broken_at_id"] == e1["log_id"]


def test_calibrated_three_tier_confidence_bands():
    """Confidence bands: >=0.85 high, 0.70-0.84 medium (needs_review), <0.70 low (needs_review + low_confidence)."""
    hi = main.classify_confidence(0.88)
    assert hi["confidence_level"] == "high"
    assert hi["needs_review"] is False
    assert hi["auto_accept_eligible"] is True

    med = main.classify_confidence(0.75)
    assert med["confidence_level"] == "medium"
    assert med["needs_review"] is True
    assert med["auto_accept_eligible"] is False

    lo = main.classify_confidence(0.62)
    assert lo["confidence_level"] == "low"
    assert lo["needs_review"] is True
    assert "low_confidence" in lo["flags"]


def test_apply_choice_rule_under_attempt_inserts_zero_not_attempted():
    """When M < N (expected_questions > len(question_grades)), missing questions get 0.0 NOT_ATTEMPTED."""
    q_grades = [
        {"question_id": "Q1", "marks_awarded": 8.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "Good"},
        {"question_id": "Q2", "marks_awarded": 6.0, "max_marks": 10.0, "confidence": 0.85, "feedback": "Ok"},
    ]
    res = main.apply_choice_rule(q_grades, choice_rule="all_compulsory", expected_questions=4, default_q_max=10.0)
    assert len(res["question_grades"]) == 4
    assert res["total_marks"] == 14.0
    assert res["max_total_marks"] == 40.0
    assert res["percentage"] == 35.0
    not_attempted = [q for q in res["question_grades"] if "Not attempted" in q.get("feedback", "")]
    assert len(not_attempted) == 2
    assert all(q["marks_awarded"] == 0.0 for q in not_attempted)


def test_image_quality_checker_flags_dark_and_blurry_images():
    """check_image_quality must flag pitch-dark or flat blurry images and accept crisp ink pages."""
    # 1. Pitch-dark image
    dark_buf = io.BytesIO()
    Image.new("RGB", (400, 500), (15, 15, 15)).save(dark_buf, format="JPEG")
    dark_res = blocks.check_image_quality(dark_buf.getvalue())
    assert dark_res["recommended_action"] == "RETAKE"
    assert "too_dark" in dark_res["issues"]

    # 2. Flat/blurry low-edge white image
    flat_buf = io.BytesIO()
    Image.new("RGB", (400, 500), (245, 245, 245)).save(flat_buf, format="JPEG")
    flat_res = blocks.check_image_quality(flat_buf.getvalue())
    assert flat_res["recommended_action"] in ("RETAKE", "WARN")
    assert "blurry_or_blank" in flat_res["issues"]

    # 3. Crisp high-contrast sheet with simulated handwritten lines
    good_img = Image.new("RGB", (600, 800), (250, 250, 250))
    draw = ImageDraw.Draw(good_img)
    for y in range(40, 760, 28):
        draw.line([(40, y), (540, y)], fill=(20, 20, 20), width=3)
        draw.rectangle([60, y - 6, 120, y + 6], fill=(15, 15, 15))
    good_buf = io.BytesIO()
    good_img.save(good_buf, format="JPEG", quality=95)
    good_res = blocks.check_image_quality(good_buf.getvalue())
    assert good_res["recommended_action"] == "ACCEPT"
    assert good_res["issues"] == []


def test_answer_key_sanity_check_endpoint():
    """POST /api/rubric/sanity-check warns on empty/too-short keys and passes valid rubrics."""
    bad = client.post("/api/rubric/sanity-check", json={"rubric": "ok", "expected_questions": 5, "max_marks": 50})
    assert bad.status_code == 200
    bad_data = bad.json()
    assert bad_data["ok"] is False
    assert len(bad_data["warnings"]) >= 1

    good = client.post(
        "/api/rubric/sanity-check",
        json={
            "rubric": (
                "Q1 (10m): Explain Dijkstra's shortest path algorithm with priority queue complexity.\n"
                "Q2 (10m): Compare MergeSort and QuickSort worst-case and space complexity.\n"
                "Q3 (10m): Define B-Tree balancing properties and insertion splits."
            ),
            "expected_questions": 3,
            "max_marks": 30,
        },
    )
    assert good.status_code == 200
    good_data = good.json()
    assert good_data["ok"] is True
    assert good_data["warnings"] == []
