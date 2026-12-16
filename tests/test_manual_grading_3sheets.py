"""T-010: Manual grading end-to-end test of 3 sample sheets via TestClient.

Exercises the full POST /grade HTTP contract (multipart upload, auth token,
image validation/saving, response shape) against 3 real sample sheets.
The AI inference layer (_grade_with_fallback) is stubbed so the test is
deterministic and does not require a live Ollama/Colab backend.
"""
import io
import json
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

import main
from main import app, PAIRING_TOKENS

# Register a valid test token so the token-gated /grade route accepts requests.
PAIRING_TOKENS["test-token"] = {
    "url": "http://test",
    "expires": datetime.now() + timedelta(hours=1),
    "created": datetime.now(),
}

AUTH_HEADERS = {"Authorization": "Bearer test-token"}

client = TestClient(app)

# Default rubric string used for all submissions.
DEFAULT_RUBRIC = (
    "Rate the answer on a scale of 0-10 for content accuracy, "
    "completeness, and clarity."
)

# The 3 sample sheets to grade (must exist in the workspace root).
SAMPLE_SHEETS = [
    "IMG_1226.jpg",
    "IMG_1227.jpg",
    "test_resized.jpg",
]

# Stubbed inference result returned by the mocked _grade_with_fallback.
STUB_GRADE_RESULT = {
    "job_id": "stubbed",
    "total_marks": 7.0,
    "max_total_marks": 10.0,
    "percentage": 70.0,
    "overall_confidence": 0.85,
    "confidence_level": "high",
    "feedback": "Stubbed grading feedback for manual grading test sheet.",
    "question_grades": [
        {
            "question_id": "Q1",
            "question_text": "Stubbed question",
            "marks_awarded": 7.0,
            "max_marks": 10.0,
            "confidence": 0.85,
            "feedback": "Stubbed per-question feedback.",
            "criterion_scores": {},
        }
    ],
    "flags": [],
    "model_used": "stub",
    "fallback_used": False,
}

# Structured results recorded at module level for reporting.
RESULTS = {}


def _load_image_bytes(filename: str) -> bytes:
    path = Path(filename)
    if not path.exists():
        raise FileNotFoundError(f"Sample sheet not found: {filename}")
    return path.read_bytes()


def _make_stub_result(job_id: str) -> dict:
    result = dict(STUB_GRADE_RESULT)
    result["job_id"] = job_id
    return result


@pytest.fixture(autouse=True)
def stub_inference(monkeypatch):
    """Replace _grade_with_fallback with a deterministic stub returning a
    valid GradeResult-shaped dict, keyed by the job_id it receives."""
    async def _fake_grade_with_fallback(**kwargs):
        job_id = kwargs.get("job_id", "stubbed")
        return _make_stub_result(job_id)

    monkeypatch.setattr(main, "_grade_with_fallback", _fake_grade_with_fallback)
    yield


@pytest.mark.parametrize("sheet_filename", SAMPLE_SHEETS)
def test_manual_grading_3_sample_sheets(sheet_filename: str):
    """Submit one sample sheet to POST /grade and assert the response shape."""
    assert Path(sheet_filename).exists(), f"Sample sheet missing: {sheet_filename}"

    image_bytes = _load_image_bytes(sheet_filename)

    files = {
        "file": (sheet_filename, io.BytesIO(image_bytes), "image/jpeg"),
    }
    data = {
        "rubric": DEFAULT_RUBRIC,
    }

    resp = client.post(
        "/grade",
        headers=AUTH_HEADERS,
        files=files,
        data=data,
    )

    # 1. Status code must be 200.
    assert resp.status_code == 200, (
        f"{sheet_filename}: expected 200, got {resp.status_code}: {resp.text}"
    )

    body = resp.json()

    # 2. Required response fields present.
    for field in (
        "job_id",
        "total_marks",
        "max_total_marks",
        "percentage",
        "overall_confidence",
        "confidence_level",
        "feedback",
        "question_grades",
    ):
        assert field in body, f"{sheet_filename}: missing field '{field}'"

    # 3. percentage is a number between 0 and 100.
    assert isinstance(body["percentage"], (int, float)), (
        f"{sheet_filename}: percentage not a number: {body['percentage']!r}"
    )
    assert 0 <= body["percentage"] <= 100, (
        f"{sheet_filename}: percentage out of range: {body['percentage']}"
    )

    # 4. confidence_level is one of high/medium/low.
    assert body["confidence_level"] in ("high", "medium", "low"), (
        f"{sheet_filename}: invalid confidence_level: {body['confidence_level']!r}"
    )

    # 5. question_grades is a list (may be empty).
    assert isinstance(body["question_grades"], list), (
        f"{sheet_filename}: question_grades not a list: {type(body['question_grades'])}"
    )

    # Record results in module-level RESULTS dict (structured).
    RESULTS[sheet_filename] = {
        "filename": sheet_filename,
        "job_id": body["job_id"],
        "total_marks": body["total_marks"],
        "max_total_marks": body["max_total_marks"],
        "percentage": body["percentage"],
        "confidence_level": body["confidence_level"],
        "feedback": body.get("feedback", "")[:200],
        "question_grades_count": len(body["question_grades"]),
        "pass": True,
    }

    # Persist all results to the JSON results file.
    results_path = Path("tests/manual_grading_3sheets_results.json")
    existing = []
    if results_path.exists():
        try:
            existing = json.loads(results_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, ValueError):
            existing = []
    existing = [e for e in existing if e.get("filename") != sheet_filename]
    existing.append(RESULTS[sheet_filename])
    results_path.write_text(json.dumps(existing, indent=2), encoding="utf-8")


def test_results_json_written():
    """Confirm the JSON results file exists with all 3 sheets recorded."""
    results_path = Path("tests/manual_grading_3sheets_results.json")
    assert results_path.exists(), "manual_grading_3sheets_results.json was not written"

    data = json.loads(results_path.read_text(encoding="utf-8"))
    recorded = {e["filename"] for e in data}
    for sheet in SAMPLE_SHEETS:
        assert sheet in recorded, f"Results missing sheet: {sheet}"
    assert len(data) == len(SAMPLE_SHEETS), (
        f"Expected {len(SAMPLE_SHEETS)} result entries, got {len(data)}"
    )
