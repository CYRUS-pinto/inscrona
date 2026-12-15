"""
tests/test_audit_endpoints.py — End-to-end tests for multi-page booklet & audit trail endpoints.
Uses isolated tmp_path fixtures from conftest.py (never touches real database.db/results/uploads).
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import main
from tests.conftest import SEEDED_JOB_ID

client = TestClient(main.app)


def test_paper_pages_endpoint_fallback():
    """Verify that a paper returns at least page 1 with an image_url."""
    resp = client.get(f"/results/{SEEDED_JOB_ID}/pages")
    assert resp.status_code == 200
    data = resp.json()
    assert data["job_id"] == SEEDED_JOB_ID
    assert data["total_pages"] >= 1
    assert "pages" in data
    assert data["pages"][0]["page_num"] == 1
    assert "image_url" in data["pages"][0]


def test_paper_page_image_serving():
    """Verify that /results/{job_id}/pages/{page_num}/image serves the page image."""
    resp = client.get(f"/results/{SEEDED_JOB_ID}/pages/1/image")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/")
    assert len(resp.content) > 500


def test_verify_hash_endpoint():
    """Verify that /results/{job_id}/verify-hash returns valid cryptographic SHA-256 fingerprint."""
    resp = client.get(f"/results/{SEEDED_JOB_ID}/verify-hash")
    assert resp.status_code == 200
    data = resp.json()
    assert data["job_id"] == SEEDED_JOB_ID
    assert data["verified"] is True
    assert len(data["sha256_hash"]) == 64


def test_audit_log_endpoint_and_override_recording():
    """Verify that an override is recorded into the audit log and retrieved via /audit-log."""
    resp_before = client.get(f"/results/{SEEDED_JOB_ID}/audit-log")
    assert resp_before.status_code == 200
    history_before = resp_before.json().get("history", [])

    override_payload = {
        "reg_no": "1MS22CS999",
        "student_name": "Fixture Student",
        "total_marks": 18.5,
        "max_total_marks": 20.0,
        "feedback": "Teacher verified: partial marks adjusted for recursion tree proof.",
    }
    resp_over = client.post(f"/results/{SEEDED_JOB_ID}/override", json=override_payload)
    assert resp_over.status_code == 200
    over_data = resp_over.json()
    assert over_data["status"] == "ok"
    assert "sha256_hash" in over_data
    assert len(over_data["sha256_hash"]) == 64
    assert "audit_entry" in over_data

    resp_after = client.get(f"/results/{SEEDED_JOB_ID}/audit-log")
    assert resp_after.status_code == 200
    history_after = resp_after.json().get("history", [])
    assert len(history_after) == len(history_before) + 1
    latest = history_after[0]
    assert latest["new_score"] == 18.5
    assert "recursion tree proof" in latest["reason"]


def test_printable_report_has_tamper_evident_seal():
    """Verify that the printable grade slip includes the cryptographic SHA-256 fingerprint seal."""
    resp = client.get(f"/results/{SEEDED_JOB_ID}/report")
    assert resp.status_code == 200
    html = resp.text
    assert "CRYPTOGRAPHIC TAMPER-EVIDENT FINGERPRINT" in html
    assert "SHA-256:" in html
    assert "VERIFIED AUTHENTIC" in html


def test_audit_log_export_csv():
    """Verify that /results/{job_id}/audit-log/export?format=csv returns CSV with correct headers."""
    resp = client.get(f"/results/{SEEDED_JOB_ID}/audit-log/export?format=csv")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "text/csv; charset=utf-8"
    assert f'attachment; filename="audit_{SEEDED_JOB_ID}.csv"' in resp.headers["content-disposition"]

    lines = resp.text.strip().split("\n")
    assert len(lines) >= 1
    header = lines[0]
    expected_headers = [
        "id", "job_id", "student_reg", "question_id",
        "old_score", "new_score", "evaluator_name",
        "reason", "timestamp", "iso_time", "sha256_hash",
    ]
    for h in expected_headers:
        assert h in header, f"Missing header: {h}"


def test_audit_log_export_json():
    """Verify that /results/{job_id}/audit-log/export?format=json returns JSON with correct structure."""
    resp = client.get(f"/results/{SEEDED_JOB_ID}/audit-log/export?format=json")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/json"
    assert f'attachment; filename="audit_{SEEDED_JOB_ID}.json"' in resp.headers["content-disposition"]

    data = resp.json()
    assert data["job_id"] == SEEDED_JOB_ID
    assert "history" in data
    assert "total_revisions" in data
    assert isinstance(data["history"], list)
    assert data["total_revisions"] == len(data["history"])


def test_audit_log_export_invalid_format():
    """Verify that invalid format parameter returns 400 error."""
    resp = client.get(f"/results/{SEEDED_JOB_ID}/audit-log/export?format=xml")
    assert resp.status_code == 400
    assert "Invalid format" in resp.json()["detail"]
    assert "csv, json" in resp.json()["detail"]


def test_audit_log_export_not_found():
    """Verify that export for non-existent job returns 404."""
    resp = client.get("/results/nonexistent_job_12345/audit-log/export?format=csv")
    assert resp.status_code == 404
    assert "Result not found" in resp.json()["detail"]
