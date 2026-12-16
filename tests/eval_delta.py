"""Outside Judge eval-delta baseline gate for `/grade`.

Baseline gate (not a regression gate yet): records metrics from a sample
grading request and logs deltas against a stored baseline. On first run the
baseline is bootstrapped from the current metrics.

Run with:
    PYTHONPATH=. .venv/Scripts/python -m pytest tests/eval_delta.py -v
"""

import io
import json
import logging
import os
import time
from datetime import datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from PIL import Image

import main
from main import PAIRING_TOKENS, app

# ---------------------------------------------------------------------------
# Test client + auth token (mirrors tests/test_sync.py pattern)
# ---------------------------------------------------------------------------

client = TestClient(app)

PAIRING_TOKENS["eval-delta-token"] = {
    "url": "http://eval-delta",
    "expires": datetime.now() + timedelta(hours=1),
    "created": datetime.now(),
}
AUTH_HEADERS = {"Authorization": "Bearer eval-delta-token"}

# ---------------------------------------------------------------------------
# Deterministic stub for _grade_with_fallback (no live Ollama/Colab needed)
# ---------------------------------------------------------------------------

STUB_GRADE_RESULT = {
    "total_marks": 7.0,
    "max_total_marks": 10.0,
    "percentage": 70.0,
    "overall_confidence": 0.85,
    "confidence_level": "high",
    "feedback": "Eval-delta baseline feedback for sample answer sheet.",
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
    "ocr_text": "Q1: Stubbed OCR transcript of the answer sheet content.",
    "model_used": "stub",
    "fallback_used": False,
    "flags": [],
}


@pytest.fixture(autouse=True)
def stub_inference(monkeypatch):
    """Replace _grade_with_fallback with a deterministic stub returning a
    valid GradeResult-shaped dict, keyed by the job_id it receives."""

    async def _fake_grade_with_fallback(**kwargs):
        return dict(STUB_GRADE_RESULT)

    monkeypatch.setattr(main, "_grade_with_fallback", _fake_grade_with_fallback)
    yield

# ---------------------------------------------------------------------------
# Paths & fixtures
# ---------------------------------------------------------------------------

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
BASELINE_PATH = os.path.join(TESTS_DIR, "eval_baseline.json")
TEST_IMAGE_PATH = os.path.join(TESTS_DIR, "test_ocr.jpg")
SAMPLE_RUBRIC = (
    "Rate the answer on a scale of 0-10 for content accuracy, "
    "completeness, and clarity."
)

REGRESSION_PCT_THRESHOLD = 0.10   # 10%
REGRESSION_TIME_MULTIPLIER = 2.0  # 2x baseline response time


def _make_minimal_jpeg() -> bytes:
    """Create a minimal valid 1x1 pixel JPEG in-memory (no file needed)."""
    buf = io.BytesIO()
    Image.new("RGB", (1, 1), (255, 255, 255)).save(buf, format="JPEG")
    return buf.getvalue()


def _sample_image_bytes() -> bytes:
    """Return test_ocr.jpg bytes if present, else a minimal in-memory JPEG."""
    if os.path.exists(TEST_IMAGE_PATH):
        with open(TEST_IMAGE_PATH, "rb") as f:
            return f.read()
    return _make_minimal_jpeg()


# ---------------------------------------------------------------------------
# Metrics collection
# ---------------------------------------------------------------------------

def compute_metrics() -> dict:
    """Run a grading request via TestClient against /grade and extract metrics."""
    image_bytes = _sample_image_bytes()
    start = time.perf_counter()
    response = client.post(
        "/grade",
        headers=AUTH_HEADERS,
        files={"file": ("test_ocr.jpg", image_bytes, "image/jpeg")},
        data={
            "rubric": SAMPLE_RUBRIC,
            "return_question_breakdown": "true",
        },
    )
    elapsed = time.perf_counter() - start

    payload = {}
    content_type = response.headers.get("content-type", "")
    if content_type.startswith("application/json"):
        try:
            payload = response.json()
        except ValueError:
            payload = {}

    return {
        "status_code": response.status_code,
        "response_time": round(elapsed, 4),
        "percentage": payload.get("percentage"),
        "question_grades_length": len(payload.get("question_grades", [])),
        "has_feedback": bool(payload.get("feedback")),
        "has_ocr_text": bool(payload.get("ocr_text")),
        "confidence_level": payload.get("confidence_level"),
    }


# ---------------------------------------------------------------------------
# Baseline persistence
# ---------------------------------------------------------------------------

def load_baseline():
    """Read baseline JSON, or None if it doesn't exist yet."""
    if not os.path.exists(BASELINE_PATH):
        return None
    with open(BASELINE_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def save_baseline(metrics: dict) -> None:
    with open(BASELINE_PATH, "w", encoding="utf-8") as f:
        json.dump(metrics, f, indent=2)


# ---------------------------------------------------------------------------
# Tests
# ---------------------------------------------------------------------------

def test_eval_delta_baseline():
    """Baseline gate: compute current metrics, load/create baseline, log deltas.

    Does NOT fail on small deltas — this is a baseline gate, not a regression
    gate yet. If the baseline did not exist before, it is created here.
    """
    current = compute_metrics()
    baseline = load_baseline()
    existed = baseline is not None
    if not existed:
        baseline = current

    # Hard assertions on current run shape
    assert current["status_code"] == 200
    assert current["response_time"] < 30.0
    assert current["percentage"] is not None
    assert isinstance(current["question_grades_length"], int)
    assert current["confidence_level"] in ("high", "medium", "low")

    # Log deltas against baseline (never fail on them here)
    if existed:
        for key in current:
            cur = current[key]
            base = baseline.get(key)
            if isinstance(cur, (int, float)) and isinstance(base, (int, float)):
                logging.info(
                    "eval-delta %s: baseline=%s current=%s change=%s",
                    key, base, cur, round(cur - base, 4),
                )
            else:
                logging.info(
                    "eval-delta %s: baseline=%s current=%s", key, base, cur
                )
    else:
        save_baseline(current)
        logging.info(
            "eval-delta baseline bootstrapped from first run: %s", current
        )


def test_eval_delta_regression():
    """Regression gate: assert no significant regression vs baseline.

    Fails (assert) if percentage change >= 10% or response time >= 2x baseline.
    """
    current = compute_metrics()
    baseline = load_baseline()
    if baseline is None:
        save_baseline(current)
        baseline = current

    assert current["status_code"] == 200

    base_pct = baseline.get("percentage")
    cur_pct = current["percentage"]
    if base_pct is not None and cur_pct is not None and base_pct != 0:
        pct_change = abs(cur_pct - base_pct) / abs(base_pct)
        assert pct_change < REGRESSION_PCT_THRESHOLD, (
            f"Percentage regression: baseline={base_pct} current={cur_pct}"
        )

    base_rt = baseline.get("response_time", 0) or 0
    cur_rt = current["response_time"]
    assert cur_rt < REGRESSION_TIME_MULTIPLIER * max(base_rt, 0.001), (
        f"Response time regression: baseline={base_rt}s current={cur_rt}s"
    )
