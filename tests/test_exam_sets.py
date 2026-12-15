"""Failing-first contract witness tests for P1: Exam Version Management (Set A / B / C)."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import blocks
import main

client = TestClient(main.app)


def test_detect_exam_set_variants():
    """detect_exam_set extracts normalized set letter from common exam headers."""
    assert blocks.detect_exam_set("MIDSEM EXAM\nQuestion Paper Set A\nQ1. Define BST") == "A"
    assert blocks.detect_exam_set("DATA STRUCTURES - SET-B\nRoll: 1MS22CS001") == "B"
    assert blocks.detect_exam_set("Paper Set: c\nAttempt any 5") == "C"
    assert blocks.detect_exam_set("Version D\nTotal Marks: 50") == "D"
    assert blocks.detect_exam_set("Q1. Explain sets and relations in discrete math.") is None
    assert blocks.detect_exam_set("") is None


def test_templates_set_label_crud_and_filter():
    """Templates support set_label creation, filtering, and persistence."""
    resp_a = client.post(
        "/api/templates",
        json={
            "name": "DS Midsem Set A",
            "subject": "Data Structures",
            "rubric": "Set A rubric: AVL rotations",
            "set_label": "A",
            "max_marks": 50.0,
        },
    )
    assert resp_a.status_code == 201, resp_a.text
    assert resp_a.json()["set_label"] == "A"

    resp_b = client.post(
        "/api/templates",
        json={
            "name": "DS Midsem Set B",
            "subject": "Data Structures",
            "rubric": "Set B rubric: Red-Black trees",
            "set_label": "B",
            "max_marks": 50.0,
        },
    )
    assert resp_b.status_code == 201, resp_b.text
    assert resp_b.json()["set_label"] == "B"

    # Filter by set_label
    filt = client.get("/api/templates?subject=Data+Structures&set_label=B")
    assert filt.status_code == 200
    items = filt.json()["templates"]
    assert len(items) == 1
    assert items[0]["name"] == "DS Midsem Set B"


def test_match_set_endpoint_routes_to_correct_template(monkeypatch):
    """POST /api/templates/match-set detects set from OCR text and returns matching template."""
    client.post(
        "/api/templates",
        json={
            "name": "OS Quiz Set A",
            "subject": "Operating Systems",
            "rubric": "Set A paging rubric",
            "set_label": "A",
            "max_marks": 20.0,
        },
    )
    client.post(
        "/api/templates",
        json={
            "name": "OS Quiz Set B",
            "subject": "Operating Systems",
            "rubric": "Set B deadlocks rubric",
            "set_label": "B",
            "max_marks": 20.0,
        },
    )

    resp = client.post(
        "/api/templates/match-set",
        json={
            "ocr_text": "UNIVERSITY EXAM\nQuestion Paper SET-B\nQ1. Explain Banker's algorithm.",
            "subject": "Operating Systems",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["detected_set"] == "B"
    assert body["matched_template"] is not None
    assert body["matched_template"]["name"] == "OS Quiz Set B"

    # Auth enforcement when INSCRONA_API_TOKEN is set
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-set-token")
    assert (
        client.post("/api/templates/match-set", json={"ocr_text": "Set A"}).status_code
        == 401
    )
