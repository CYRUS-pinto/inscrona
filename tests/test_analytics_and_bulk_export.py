"""Failing-first contract witness tests for P4 (Subject Analytics) & P5 (Bulk Filtered CSV Export)."""

import csv
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


def _seed_subject_results(results_dir: Path):
    papers = [
        {
            "job_id": "SUBJ_DS_01",
            "reg_no": "1MS22CS001",
            "student_name": "Alice",
            "subject": "Data Structures",
            "program": "B.E. CSE",
            "semester": "4",
            "total_marks": 45.0,
            "max_total_marks": 50.0,
            "percentage": 90.0,
            "confidence_level": "high",
            "sha256_verification_hash": "hash1",
        },
        {
            "job_id": "SUBJ_DS_02",
            "reg_no": "1MS22CS002",
            "student_name": "=CMD('calc')",
            "subject": "Data Structures",
            "program": "B.E. CSE",
            "semester": "4",
            "total_marks": 15.0,
            "max_total_marks": 50.0,
            "percentage": 30.0,
            "confidence_level": "medium",
            "sha256_verification_hash": "hash2",
        },
        {
            "job_id": "SUBJ_OS_01",
            "reg_no": "1MS22CS003",
            "student_name": "Charlie",
            "subject": "Operating Systems",
            "program": "B.E. CSE",
            "semester": "5",
            "total_marks": 40.0,
            "max_total_marks": 50.0,
            "percentage": 80.0,
            "confidence_level": "high",
            "sha256_verification_hash": "hash3",
        },
    ]
    for p in papers:
        (results_dir / f"{p['job_id']}_grade.json").write_text(
            json.dumps(p, indent=2), encoding="utf-8"
        )


def test_subject_level_analytics_aggregation(seeded_paper):
    """GET /analytics/subjects aggregates mean, high, low, and pass_rate per subject."""
    _seed_subject_results(seeded_paper["results"])
    resp = client.get("/analytics/subjects")
    assert resp.status_code == 200, resp.text
    subjects = {s["subject"]: s for s in resp.json()["subjects"]}

    assert "Data Structures" in subjects
    ds = subjects["Data Structures"]
    assert ds["paper_count"] == 2
    assert ds["mean_percentage"] == 60.0
    assert ds["highest_percentage"] == 90.0
    assert ds["lowest_percentage"] == 30.0
    assert ds["pass_rate"] == 50.0

    assert "Operating Systems" in subjects
    assert subjects["Operating Systems"]["paper_count"] == 1
    assert subjects["Operating Systems"]["pass_rate"] == 100.0


def test_bulk_csv_export_filters_and_neutralizes_formulas(seeded_paper, monkeypatch):
    """GET /export/csv/bulk filters by subject/semester, neutralizes CSV formulas, and enforces auth."""
    _seed_subject_results(seeded_paper["results"])

    resp = client.get("/export/csv/bulk?subject=Data+Structures&semester=4")
    assert resp.status_code == 200, resp.text
    assert "text/csv" in resp.headers.get("content-type", "")

    rows = list(csv.DictReader(io.StringIO(resp.text)))
    assert len(rows) == 2
    names = {r["student_name"] for r in rows}
    assert "Alice" in names
    # Formula injection neutralized with leading single quote
    assert "'=CMD('calc')" in names
    assert "=CMD('calc')" not in names

    # Auth check
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-export-token")
    assert client.get("/analytics/subjects").status_code == 401
    assert client.get("/export/csv/bulk").status_code == 401
