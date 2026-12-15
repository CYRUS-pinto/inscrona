"""Failing-first contract witness tests for Exam Templates CRUD (Feature #10/#16):
- POST /api/templates (create reusable exam structure: name, subject, rubric, choice_rule, expected_questions, max_marks)
- GET /api/templates (list all + optional ?subject= filter)
- GET /api/templates/{template_id} (get single + 404 on missing)
- DELETE /api/templates/{template_id} (delete + 404 on missing)
- Validation errors (empty name / max_marks <= 0)
- Auth enforcement when INSCRONA_API_TOKEN is set
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


def test_exam_templates_crud_lifecycle():
    """Full create -> list -> filter -> get -> delete -> 404 lifecycle."""
    payload = {
        "name": "DS Midsem Best 5 of 7",
        "subject": "Data Structures",
        "rubric": "Q1-Q7: 10 marks each, award partial credit for complexity analysis.",
        "choice_rule": "best_5_of_7",
        "expected_questions": 5,
        "max_marks": 50.0,
    }
    create_resp = client.post("/api/templates", json=payload)
    assert create_resp.status_code == 201, create_resp.text
    created = create_resp.json()
    tid = created["id"]
    assert tid
    assert created["name"] == payload["name"]
    assert created["subject"] == "Data Structures"
    assert created["choice_rule"] == "best_5_of_7"
    assert created["expected_questions"] == 5
    assert created["max_marks"] == 50.0

    # Create a second template in a different subject
    create_resp2 = client.post(
        "/api/templates",
        json={
            "name": "OS Endsem",
            "subject": "Operating Systems",
            "rubric": "Grade scheduling and deadlock proofs.",
            "choice_rule": "all_compulsory",
            "expected_questions": 4,
            "max_marks": 40.0,
        },
    )
    assert create_resp2.status_code == 201

    # List all
    list_resp = client.get("/api/templates")
    assert list_resp.status_code == 200
    items = list_resp.json()["templates"]
    assert len(items) == 2

    # Filter by subject
    filt_resp = client.get("/api/templates?subject=Data+Structures")
    assert filt_resp.status_code == 200
    filt_items = filt_resp.json()["templates"]
    assert len(filt_items) == 1
    assert filt_items[0]["id"] == tid

    # Get by ID
    get_resp = client.get(f"/api/templates/{tid}")
    assert get_resp.status_code == 200
    assert get_resp.json()["name"] == payload["name"]

    # Delete
    del_resp = client.delete(f"/api/templates/{tid}")
    assert del_resp.status_code == 200
    assert del_resp.json()["deleted"] is True

    # Subsequent get and delete return 404
    assert client.get(f"/api/templates/{tid}").status_code == 404
    assert client.delete(f"/api/templates/{tid}").status_code == 404


def test_exam_templates_validation_and_not_found():
    """Invalid payloads must return 422/400; unknown template ID returns 404."""
    assert client.get("/api/templates/nonexistent_tpl_999").status_code == 404
    bad_empty_name = client.post(
        "/api/templates",
        json={"name": "", "subject": "CS", "rubric": "Test", "max_marks": 20.0},
    )
    assert bad_empty_name.status_code in (400, 422)

    bad_marks = client.post(
        "/api/templates",
        json={"name": "Bad Marks", "subject": "CS", "rubric": "Test", "max_marks": -5.0},
    )
    assert bad_marks.status_code in (400, 422)


def test_exam_templates_require_auth_when_token_set(monkeypatch):
    """All /api/templates endpoints must enforce INSCRONA_API_TOKEN when configured."""
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-token-123")
    assert client.get("/api/templates").status_code == 401
    assert client.post("/api/templates", json={"name": "X", "subject": "Y", "rubric": "Z", "max_marks": 10}).status_code == 401

    headers = {"Authorization": "Bearer faculty-secret-token-123"}
    assert client.get("/api/templates", headers=headers).status_code == 200
