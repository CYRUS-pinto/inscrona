"""Failing-first contract witness tests for P2: Mid-Grading Single-Question Regrade + Diff."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import db_audit
import main

client = TestClient(main.app)


def test_regrade_single_question_updates_marks_hash_and_returns_diff(seeded_paper, monkeypatch):
    """POST /api/results/regrade-question regrades one question, updates total/hash/audit, and returns mark diff."""
    job_id = seeded_paper["job_id"]
    old_hash = seeded_paper["sha256_hash"]

    # Seeded paper has Q1=7.5/10, Q2=8.0/10, total=15.5/20.
    # Mock single-question LLM grader to award 9.5/10 for Q2 under updated rubric.
    def fake_regrade(ocr_text: str, question_id: str, updated_rubric: str, max_marks: float):
        assert question_id == "Q2"
        assert "base case" in updated_rubric.lower()
        return {
            "marks_awarded": 9.5,
            "confidence": 0.92,
            "feedback": "Updated rubric: full credit for termination condition.",
        }

    monkeypatch.setattr(main, "_regrade_single_question_sync", fake_regrade, raising=False)

    resp = client.post(
        "/api/results/regrade-question",
        json={
            "question_id": "Q2",
            "updated_rubric": "Award full marks if recursion base case termination is clearly stated.",
            "job_ids": [job_id],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["question_id"] == "Q2"
    assert body["regraded_count"] == 1
    diff = body["diffs"][0]
    assert diff["job_id"] == job_id
    assert diff["old_marks"] == 8.0
    assert diff["new_marks"] == 9.5
    assert diff["delta"] == 1.5
    assert diff["old_total"] == 15.5
    assert diff["new_total"] == 17.0

    # Verify persisted JSON updated total, percentage, Q2 marks, and cryptographic hash
    saved = json.loads((seeded_paper["results"] / f"{job_id}_grade.json").read_text(encoding="utf-8"))
    assert saved["total_marks"] == 17.0
    assert saved["percentage"] == 85.0
    assert saved["sha256_verification_hash"] != old_hash
    q2 = next(q for q in saved["question_grades"] if q["question_id"] == "Q2")
    assert q2["marks_awarded"] == 9.5

    # Verify audit trail recorded the regrade
    history = db_audit.get_audit_history(job_id, db_path=seeded_paper["db_path"])
    assert any(h.get("reason") == "regrade_question" for h in history)


def test_regrade_question_validation_and_auth(monkeypatch):
    """Empty inputs fail validation (422) and INSCRONA_API_TOKEN gates the endpoint (401)."""
    bad = client.post(
        "/api/results/regrade-question",
        json={"question_id": "", "updated_rubric": "Some rubric"},
    )
    assert bad.status_code in (400, 422)

    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-regrade-token")
    unauth = client.post(
        "/api/results/regrade-question",
        json={"question_id": "Q1", "updated_rubric": "Updated key"},
    )
    assert unauth.status_code == 401
