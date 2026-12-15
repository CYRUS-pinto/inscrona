"""tests/test_security_and_regressions.py — Regression suite for Phase 1 backend fixes (#11/#13).

Covers:
1. job_id path traversal rejection (400/404)
2. HTML XSS escaping in GET /results/{job_id}/report
3. CSV formula injection neutralization (= + - @) in both CSV export endpoints
4. Tamper detection: /verify-hash returns verified=False after JSON modification
5. POST /results/{job_id}/approve persists verification & writes an audit log entry
6. No fabricated marks on LLM JSON parse failure (cloud_api & start_worker)
7. GET /results/{job_id} never mutates stored totals or invents best_(N-1)_of_N
8. POST /grade defaults to local Ollama (no silent cloud/Colab burst)
9. /sentry-debug route removed (404)
10. booklet_service image resize (<=2000px longest edge) & PDF helper
"""
import asyncio
import csv
import io
import json
from pathlib import Path
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import booklet_service
import cloud_api
import db_audit
import main
import start_worker
from tests.conftest import SEEDED_JOB_ID

client = TestClient(main.app)


def _jpeg_bytes(size=(120, 160), color=(240, 240, 240)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color=color).save(buf, "JPEG")
    return buf.getvalue()


@pytest.mark.parametrize(
    "bad_id",
    [
        "..%2Fmain",
        "bad;id",
        "bad$id",
        "a" * 80,
        "foo..bar",
    ],
)
def test_job_id_traversal_and_invalid_chars_rejected(bad_id):
    """Invalid/traversal job_id values must be rejected with 400 or 404 (never 200/500)."""
    for url in (
        f"/results/{bad_id}",
        f"/results/{bad_id}/report",
        f"/results/{bad_id}/verify-hash",
        f"/results/{bad_id}/pages",
        f"/results/{bad_id}/audit-log",
        f"/results/{bad_id}/image",
    ):
        resp = client.get(url)
        assert resp.status_code in (400, 404), f"{url} returned {resp.status_code}"

    # Also test booklet upload with traversal job_id
    resp = client.post(
        "/api/booklet/upload",
        data={"job_id": "../escape"},
        files=[("files", ("p1.jpg", _jpeg_bytes(), "image/jpeg"))],
    )
    assert resp.status_code == 400


def test_report_html_escapes_script_injection(seeded_paper):
    """GET /results/{job_id}/report must HTML-escape <script> in student_name & feedback."""
    res_file = seeded_paper["results"] / f"{SEEDED_JOB_ID}_grade.json"
    data = json.loads(res_file.read_text(encoding="utf-8"))
    xss_payload = "<script>alert('xss')</script>"
    data["student_name"] = xss_payload
    data["feedback"] = f"Good {xss_payload}"
    res_file.write_text(json.dumps(data), encoding="utf-8")

    resp = client.get(f"/results/{SEEDED_JOB_ID}/report")
    assert resp.status_code == 200
    assert xss_payload not in resp.text, "Unescaped <script> tag found in /report HTML!"
    assert "&lt;script&gt;" in resp.text


def test_csv_formula_injection_neutralized(seeded_paper):
    """Both CSV exports must neutralize cells starting with =, +, -, or @."""
    res_file = seeded_paper["results"] / f"{SEEDED_JOB_ID}_grade.json"
    data = json.loads(res_file.read_text(encoding="utf-8"))
    data["student_name"] = "=CMD|' /C calc'!A0"
    data["feedback"] = "+1+1"
    res_file.write_text(json.dumps(data), encoding="utf-8")

    # Seed an audit entry with a formula-prefixed reason
    db_audit.record_audit_log(
        job_id=SEEDED_JOB_ID,
        student_reg="1MS22CS999",
        question_id="TOTAL",
        old_score=15.5,
        new_score=16.0,
        evaluator_name="@evil_eval",
        reason="-2+3 formula",
        db_path=seeded_paper["db_path"],
    )

    # 1. Main results CSV export
    resp1 = client.get("/results/export.csv")
    assert resp1.status_code == 200
    rows1 = list(csv.DictReader(io.StringIO(resp1.text)))
    assert rows1, "Expected at least one row in /results/export.csv"
    row = next(r for r in rows1 if r["job_id"] == SEEDED_JOB_ID)
    assert not row["student_name"].startswith("="), f"Unescaped formula in student_name: {row['student_name']!r}"
    assert not row["feedback"].startswith("+"), f"Unescaped formula in feedback: {row['feedback']!r}"

    # 2. Audit log CSV export
    resp2 = client.get(f"/results/{SEEDED_JOB_ID}/audit-log/export?format=csv")
    assert resp2.status_code == 200
    rows2 = list(csv.DictReader(io.StringIO(resp2.text)))
    assert rows2, "Expected at least one row in audit CSV export"
    assert not rows2[0]["evaluator_name"].startswith("@"), f"Unescaped @ in evaluator_name: {rows2[0]['evaluator_name']!r}"
    assert not rows2[0]["reason"].startswith("-"), f"Unescaped - in reason: {rows2[0]['reason']!r}"


def test_verify_hash_detects_tampered_json(seeded_paper):
    """Modifying total_marks on disk without updating hash must make verify-hash return verified=False."""
    res_file = seeded_paper["results"] / f"{SEEDED_JOB_ID}_grade.json"
    data = json.loads(res_file.read_text(encoding="utf-8"))
    # Baseline must verify True
    r_ok = client.get(f"/results/{SEEDED_JOB_ID}/verify-hash")
    assert r_ok.status_code == 200
    assert r_ok.json()["verified"] is True

    # Tamper with marks on disk
    data["total_marks"] = 20.0
    res_file.write_text(json.dumps(data), encoding="utf-8")

    r_tampered = client.get(f"/results/{SEEDED_JOB_ID}/verify-hash")
    assert r_tampered.status_code == 200
    body = r_tampered.json()
    assert body["verified"] is False, "verify-hash failed to detect tampered total_marks!"

    # Report must not falsely claim VERIFIED AUTHENTIC when tampered
    r_report = client.get(f"/results/{SEEDED_JOB_ID}/report")
    assert r_report.status_code == 200
    assert "VERIFIED AUTHENTIC" not in r_report.text


def test_approve_writes_audit_entry_and_updates_json(seeded_paper):
    """POST /results/{job_id}/approve must set faculty_verified=True and write an audit log entry."""
    before = db_audit.get_audit_history(SEEDED_JOB_ID, db_path=seeded_paper["db_path"])
    resp = client.post(f"/results/{SEEDED_JOB_ID}/approve")
    assert resp.status_code == 200
    assert resp.json().get("faculty_verified") is True

    res_file = seeded_paper["results"] / f"{SEEDED_JOB_ID}_grade.json"
    saved = json.loads(res_file.read_text(encoding="utf-8"))
    assert saved.get("faculty_verified") is True

    after = db_audit.get_audit_history(SEEDED_JOB_ID, db_path=seeded_paper["db_path"])
    assert len(after) == len(before) + 1, "approve endpoint did not record an audit log entry!"


def test_cloud_api_parse_failure_no_fabricated_marks():
    """cloud_api.parse_cloud_grading_response must NEVER fabricate 5.0 marks on unparseable output."""
    res = cloud_api.parse_cloud_grading_response("Sorry, I cannot grade this image right now.")
    assert res["total_marks"] == 0.0, f"Fabricated marks on parse failure: {res['total_marks']}"
    assert res["confidence"] == 0.0, f"Fabricated confidence on parse failure: {res['confidence']}"
    assert "needs_review" in res.get("flags", []) or res.get("error")


def test_start_worker_parse_failure_no_fabricated_marks(monkeypatch):
    """start_worker /grade must NEVER fabricate 10/10 marks when LLM returns invalid JSON."""
    worker_app = start_worker.create_app()
    worker_client = TestClient(worker_app)

    call_idx = {"n": 0}

    def fake_post(url, json=None, timeout=120):
        call_idx["n"] += 1
        resp = MagicMock()
        if call_idx["n"] == 1:
            resp.json.return_value = {"response": "Q1: Binary tree answer text"}
        else:
            resp.json.return_value = {"response": "NOT VALID JSON OUTPUT AT ALL"}
        return resp

    monkeypatch.setattr(start_worker.requests, "post", fake_post)

    resp = worker_client.post(
        "/grade",
        files={"file": ("sheet.jpg", _jpeg_bytes(), "image/jpeg")},
        data={"rubric": "Grade out of 10"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_marks"] == 0, f"start_worker fabricated marks: {body['total_marks']}"
    assert body["overall_confidence"] == 0.0
    assert "needs_review" in body.get("flags", []) or body.get("error")


def test_get_result_does_not_mutate_totals(seeded_paper):
    """GET /results/{job_id} must NOT silently mutate total_marks/max_total_marks or invent best_(N-1)_of_N."""
    res_file = seeded_paper["results"] / f"{SEEDED_JOB_ID}_grade.json"
    data = json.loads(res_file.read_text(encoding="utf-8"))
    # Deliberately give 3 questions where sum(marks_awarded)=15, max_total_marks=20, stored total_marks=12.0
    data["total_marks"] = 12.0
    data["max_total_marks"] = 20.0
    data["percentage"] = 60.0
    data["question_grades"] = [
        {"question_id": "Q1", "marks_awarded": 5.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "ok"},
        {"question_id": "Q2", "marks_awarded": 5.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "ok"},
        {"question_id": "Q3", "marks_awarded": 5.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "ok"},
    ]
    res_file.write_text(json.dumps(data), encoding="utf-8")

    resp = client.get(f"/results/{SEEDED_JOB_ID}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_marks"] == 12.0, f"GET /results mutated total_marks to {body['total_marks']}"
    assert body["max_total_marks"] == 20.0, f"GET /results mutated max_total_marks to {body['max_total_marks']}"
    assert not any("best_" in str(f) for f in body.get("flags", []))


def test_grade_defaults_to_local_not_cloud_or_colab(monkeypatch):
    """POST /grade with default params must run local Ollama and NOT invoke Cloud API or Colab."""
    canned = json.dumps({
        "total_marks": 8.0,
        "max_total_marks": 10.0,
        "percentage": 80.0,
        "overall_confidence": 0.9,
        "confidence_level": "high",
        "feedback": "Local grading ok.",
        "question_grades": [],
    })

    def fake_ollama(model, *a, **k):
        return "Q1: Sample student answer." if model == "glm-ocr" else canned

    async def forbid_cloud(*a, **k):
        raise AssertionError("Cloud API must NOT be called by default!")

    async def forbid_colab(*a, **k):
        raise AssertionError("Colab burst must NOT be called by default!")

    monkeypatch.setenv("MISTRAL_API_KEY", "fake_key_should_not_be_used_by_default")
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "http://mocked-colab/")
    monkeypatch.setattr(main, "_ollama_generate", fake_ollama)
    monkeypatch.setattr(main, "cloud_grade", forbid_cloud, raising=False)
    monkeypatch.setattr(main, "_colab_grade_endpoint", forbid_colab)

    resp = client.post(
        "/grade",
        files={"file": ("sheet.jpg", _jpeg_bytes(), "image/jpeg")},
        data={"rubric": "Grade out of 10"},
    )
    assert resp.status_code == 200, f"Expected 200 from local default /grade, got {resp.status_code}: {resp.text}"
    body = resp.json()
    assert body["total_marks"] == 8.0
    assert body.get("fallback_used") is False


def test_sentry_debug_route_removed():
    """GET /sentry-debug must be removed and return 404."""
    resp = client.get("/sentry-debug")
    assert resp.status_code == 404


def test_booklet_resize_oversized_image():
    """Oversized booklet page (>2000px longest edge) must be resized down to <=2000px."""
    big_bytes = _jpeg_bytes(size=(2600, 1300))
    resp = client.post(
        "/api/booklet/upload",
        data={"job_id": "testresize1"},
        files=[("files", ("big.jpg", big_bytes, "image/jpeg"))],
    )
    assert resp.status_code == 200
    page = resp.json()["pages"][0]
    assert max(page["width"], page["height"]) <= 2000, (
        f"Expected longest edge <= 2000px, got {page['width']}x{page['height']}"
    )
    assert hasattr(booklet_service, "process_booklet_pdf"), (
        "booklet_service.py must implement process_booklet_pdf"
    )
