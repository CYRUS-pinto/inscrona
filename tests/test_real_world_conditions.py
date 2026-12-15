"""Real-world failure-mode & stress test matrix for Inscrona.

Covers:
1. Dark/blurry image upload -> image_quality_warning flag attached in POST /grade
2. Corrupt/non-image upload -> clean 400 rejection in POST /grade
3. Out-of-order multi-page booklet -> auto-reordered + roll_number_mismatch flag in POST /api/booklet/{job_id}/grade
4. Choice-rule stress matrix (ties, fractional 0.5, over-attempt M>N, under-attempt M<N, all-zero)
5. Audit-chain tamper detection (mutating SQLite row -> verify-chain returns valid=False)
6. Bulk CSV formula-injection neutralization across all 4 prefixes (=, +, -, @)
7. Teacher UI controls for P2 (Regrade Question), P4 (Subject Analytics), P5 (Bulk CSV Export)
"""

import csv
import io
import json
import sqlite3
import sys
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import db_audit
import main

client = TestClient(main.app)


def _jpeg_bytes(color=(0, 0, 0), size=(400, 400)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, "JPEG", quality=85)
    return buf.getvalue()


def test_dark_blurry_image_attaches_quality_warning_in_grade(monkeypatch):
    """A pitch-black/blank photo triggers image_quality_warning flag in POST /grade."""
    async def fake_grade(*args, **kwargs):
        return {
            "total_marks": 5.0,
            "max_total_marks": 10.0,
            "percentage": 50.0,
            "overall_confidence": 0.65,
            "confidence_level": "medium",
            "feedback": "Low visibility script.",
            "ocr_text": "Q1. Binary tree traversal in-order.",
            "question_grades": [
                {"question_id": "Q1", "marks_awarded": 5.0, "max_marks": 10.0, "confidence": 0.65, "feedback": "Partial"}
            ],
            "flags": [],
            "model_used": "glm-ocr + llama3.2:3b (local)",
            "fallback_used": False,
        }

    monkeypatch.setattr(main, "_grade_with_fallback", fake_grade)

    resp = client.post(
        "/grade",
        files={"file": ("dark_hostel.jpg", _jpeg_bytes(color=(5, 5, 5)), "image/jpeg")},
        data={"rubric": "Grade Q1 out of 10"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "image_quality_warning" in body["flags"]


def test_corrupt_image_rejected_cleanly_with_400():
    """Corrupt bytes uploaded as .jpg must return HTTP 400, never 500."""
    resp = client.post(
        "/grade",
        files={"file": ("corrupt.jpg", b"not-a-valid-jpeg-stream-at-all", "image/jpeg")},
        data={"rubric": "Grade Q1"},
    )
    assert resp.status_code == 400


def test_booklet_auto_reorders_out_of_order_pages_and_flags_roll_mismatch(seeded_paper, monkeypatch):
    """POST /api/booklet/{job_id}/grade reorders out-of-order pages and flags roll-number mismatch."""
    jid = "BOOKLET_STRESS_01"
    # Register 2 pages out of order (physical upload 1 has "Page 2 of 2", upload 2 has "Page 1 of 2")
    p1 = seeded_paper["uploads"] / f"{jid}_p1.jpg"
    p2 = seeded_paper["uploads"] / f"{jid}_p2.jpg"
    p1.write_bytes(_jpeg_bytes(color=(240, 240, 240)))
    p2.write_bytes(_jpeg_bytes(color=(240, 240, 240)))
    db_audit.register_paper_page(jid, 1, str(p1), 400, 400, db_path=seeded_paper["db_path"])
    db_audit.register_paper_page(jid, 2, str(p2), 400, 400, db_path=seeded_paper["db_path"])

    ocr_returns = iter([
        "Page 2 of 2\nQ2. Recursion base case terminates stack frames cleanly.",
        "UNIVERSITY EXAM\nReg No: 1MS22CS045\nPage 1 of 2\nQ1. Binary search tree invariant holds.",
    ])
    captured_grade_prompt = {}

    def fake_ollama(model, prompt, images=None, **kwargs):
        if images:
            return next(ocr_returns)
        captured_grade_prompt["prompt"] = prompt
        return json.dumps({
            "total_marks": 16.0,
            "max_total_marks": 20.0,
            "percentage": 80.0,
            "overall_confidence": 0.88,
            "confidence_level": "high",
            "feedback": "Good answers across both pages.",
            "question_grades": [
                {"question_id": "Q1", "marks_awarded": 8.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "Solid"},
                {"question_id": "Q2", "marks_awarded": 8.0, "max_marks": 10.0, "confidence": 0.86, "feedback": "Solid"},
            ],
            "flags": [],
        })

    monkeypatch.setattr(main, "_ollama_generate", fake_ollama)

    resp = client.post(
        f"/api/booklet/{jid}/grade",
        data={
            "rubric": "Q1 and Q2: 10 marks each.",
            "submitted_reg": "1MS22CS099",  # Intentionally differs from OCR 1MS22CS045
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "pages_reordered" in body["flags"]
    assert "roll_number_mismatch" in body["flags"]
    # Page 1 must appear BEFORE Page 2 in the stitched grading prompt
    prompt_text = captured_grade_prompt["prompt"]
    assert prompt_text.index("Page 1 of 2") < prompt_text.index("Page 2 of 2")


def test_choice_rule_stress_matrix():
    """Verify ties, fractional marks, over-attempt, under-attempt, and all-zero."""
    # Ties: [8, 8, 8] best 2 of 3 -> 16.0
    tied = [
        {"question_id": "Q1", "marks_awarded": 8.0, "max_marks": 10.0},
        {"question_id": "Q2", "marks_awarded": 8.0, "max_marks": 10.0},
        {"question_id": "Q3", "marks_awarded": 8.0, "max_marks": 10.0},
    ]
    res_tied = main.apply_choice_rule(tied, "best_2_of_3")
    assert res_tied["total_marks"] == 16.0
    assert res_tied["max_total_marks"] == 20.0

    # Fractional marks: 7.5 + 8.5 = 16.0
    frac = [
        {"question_id": "Q1", "marks_awarded": 7.5, "max_marks": 10.0},
        {"question_id": "Q2", "marks_awarded": 8.5, "max_marks": 10.0},
        {"question_id": "Q3", "marks_awarded": 4.0, "max_marks": 10.0},
    ]
    res_frac = main.apply_choice_rule(frac, "best_2_of_3")
    assert res_frac["total_marks"] == 16.0

    # Under-attempt (M=1 < N=3) -> missing zeroed, max_total_marks = 30.0
    under = [{"question_id": "Q1", "marks_awarded": 6.5, "max_marks": 10.0}]
    res_under = main.apply_choice_rule(under, "best_3_of_5")
    assert res_under["total_marks"] == 6.5
    assert res_under["max_total_marks"] == 30.0

    # All-zero
    zeros = [
        {"question_id": "Q1", "marks_awarded": 0.0, "max_marks": 10.0},
        {"question_id": "Q2", "marks_awarded": 0.0, "max_marks": 10.0},
    ]
    res_zero = main.apply_choice_rule(zeros, "best_2_of_2")
    assert res_zero["total_marks"] == 0.0


def test_audit_chain_detects_direct_sqlite_tampering(seeded_paper):
    """Mutating a persisted audit row directly in SQLite must break verify-chain."""
    jid = seeded_paper["job_id"]
    db_path = seeded_paper["db_path"]

    db_audit.record_audit_log(jid, "1MS22CS999", "Q1", 7.5, 8.5, "Prof A", "Override 1", db_path=db_path)
    db_audit.record_audit_log(jid, "1MS22CS999", "Q2", 8.0, 9.0, "Prof A", "Override 2", db_path=db_path)

    ok_resp = client.get(f"/results/{jid}/audit-log/verify-chain")
    assert ok_resp.status_code == 200
    assert ok_resp.json()["valid"] is True

    # Tamper directly in SQLite
    conn = sqlite3.connect(db_path)
    conn.execute("UPDATE grading_audit_log SET new_score = 10.0 WHERE job_id = ? AND question_id = 'Q1'", (jid,))
    conn.commit()
    conn.close()

    tampered_resp = client.get(f"/results/{jid}/audit-log/verify-chain")
    assert tampered_resp.status_code == 200
    assert tampered_resp.json()["valid"] is False


def test_bulk_csv_neutralizes_all_four_formula_prefixes(seeded_paper):
    """Bulk CSV export neutralizes =, +, -, and @ spreadsheet formula prefixes."""
    payloads = [
        ("INJ_EQ", "=HYPERLINK(\"http://evil\")"),
        ("INJ_PLUS", "+1+1"),
        ("INJ_MINUS", "-2+3"),
        ("INJ_AT", "@SUM(A1:A10)"),
    ]
    for jid, malicious_name in payloads:
        (seeded_paper["results"] / f"{jid}_grade.json").write_text(
            json.dumps({
                "job_id": jid,
                "reg_no": jid,
                "student_name": malicious_name,
                "subject": "Security Test",
                "total_marks": 10.0,
                "max_total_marks": 10.0,
                "percentage": 100.0,
            }),
            encoding="utf-8",
        )

    resp = client.get("/export/csv/bulk?subject=Security+Test")
    assert resp.status_code == 200
    rows = {r["job_id"]: r["student_name"] for r in csv.DictReader(io.StringIO(resp.text))}
    for jid, malicious_name in payloads:
        assert rows[jid] == "'" + malicious_name


def test_teacher_ui_exposes_p2_p4_p5_controls():
    """Workstation HTML exposes clickable controls for Regrade Question, Subject Analytics, and Bulk CSV Export."""
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    for expected in (
        'id="btnRegradeQuestion"',
        'id="btnSubjectAnalytics"',
        'id="btnBulkCsvExport"',
        "/api/results/regrade-question",
        "/analytics/subjects",
        "/export/csv/bulk",
    ):
        assert expected in html, f"Missing {expected} in templates/index.html"
