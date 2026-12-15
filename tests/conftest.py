"""tests/conftest.py — Global test isolation & deterministic fixtures.

Guarantees pytest NEVER mutates real database.db, results/, or uploads/,
never sends Sentry telemetry, and never leaks live Colab/Cloud env vars.
"""
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

# Disable Sentry BEFORE main is imported
os.environ["SENTRY_DSN"] = ""

import pytest
from PIL import Image, ImageDraw

import booklet_service
import db_audit
import main
from batch import StagedBatchManager

SEEDED_JOB_ID = "FIXTURE_PAPER_01"


def _make_exam_image(path: Path, size=(600, 800), bands=4) -> Path:
    """Generate a synthetic white-paper image with dark horizontal ink bands."""
    img = Image.new("RGB", size, color="white")
    draw = ImageDraw.Draw(img)
    y = 30
    for i in range(bands):
        # Draw thick dark horizontal bars simulating handwritten/printed lines
        draw.rectangle([30, y, size[0] - 40, y + 28], fill=(20, 20, 20))
        draw.rectangle([30, y + 36, size[0] - 80, y + 54], fill=(35, 35, 35))
        y += 140
    img.save(path, "JPEG", quality=90)
    return path


@pytest.fixture(autouse=True)
def isolate_workspace(tmp_path, monkeypatch):
    """Redirect all DB, uploads, results, and external-service config to tmp_path."""
    tmp_uploads = tmp_path / "uploads"
    tmp_results = tmp_path / "results"
    tmp_uploads.mkdir(parents=True, exist_ok=True)
    tmp_results.mkdir(parents=True, exist_ok=True)
    tmp_db = str(tmp_path / "test_inscrona.db")

    # 1. Clear external cloud/colab/sentry env vars & module globals
    for var in (
        "SENTRY_DSN",
        "COLAB_INFERENCE_URL",
        "MISTRAL_API_KEY",
        "GEMINI_API_KEY",
        "OPENROUTER_API_KEY",
        "INSCRONA_API_TOKEN",
        "INSCRONA_HMAC_SECRET",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "", raising=False)
    if hasattr(main, "_breaker_reset"):
        main._breaker_reset()

    # 2. Redirect filesystem directories
    monkeypatch.setattr(main, "UPLOAD_DIR", tmp_uploads, raising=False)
    monkeypatch.setattr(main, "RESULT_DIR", tmp_results, raising=False)
    monkeypatch.setattr(booklet_service, "UPLOAD_DIR", tmp_uploads, raising=False)

    # 3. Redirect SQLite database (including default-arg calls to "database.db")
    monkeypatch.setattr(db_audit, "DEFAULT_DB_PATH", tmp_db, raising=False)
    monkeypatch.setattr(main, "DB_PATH", tmp_db, raising=False)

    _orig_get_db_conn = db_audit.get_db_connection

    def _isolated_get_db_connection(db_path: str = "database.db"):
        target = tmp_db if db_path in ("database.db", "./database.db", "") else db_path
        return _orig_get_db_conn(target)

    monkeypatch.setattr(db_audit, "get_db_connection", _isolated_get_db_connection)

    # Initialize audit & batch tables in isolated DB
    db_audit.init_audit_db(tmp_db)
    isolated_batch_mgr = StagedBatchManager(db_path=tmp_db)
    asyncio.run(isolated_batch_mgr.init_db())
    monkeypatch.setattr(main, "batch_mgr", isolated_batch_mgr, raising=False)

    # Prevent batch endpoints from firing real background Ollama tasks during HTTP tests
    async def _noop_async(*args, **kwargs):
        return None

    monkeypatch.setattr(main, "_run_staged_batch_pipeline", _noop_async, raising=False)
    monkeypatch.setattr(main, "_process_phase2_grading", _noop_async, raising=False)

    # 4. Seed a deterministic fixture paper in tmp_uploads + tmp_results + tmp_db
    img_path = _make_exam_image(tmp_uploads / f"{SEEDED_JOB_ID}.jpg", size=(600, 800), bands=4)
    q_grades = [
        {
            "question_id": "Q1",
            "marks_awarded": 7.5,
            "max_marks": 10.0,
            "confidence": 0.9,
            "feedback": "Clear binary tree explanation.",
        },
        {
            "question_id": "Q2",
            "marks_awarded": 8.0,
            "max_marks": 10.0,
            "confidence": 0.85,
            "feedback": "Good recursion tree proof.",
        },
    ]
    valid_hash = db_audit.compute_grade_slip_sha256(
        SEEDED_JOB_ID, "1MS22CS999", 15.5, 20.0, q_grades
    )
    seeded_payload = {
        "job_id": SEEDED_JOB_ID,
        "reg_no": "1MS22CS999",
        "student_name": "Fixture Student",
        "total_marks": 15.5,
        "max_total_marks": 20.0,
        "percentage": 77.5,
        "overall_confidence": 0.88,
        "confidence_level": "high",
        "feedback": "Solid conceptual understanding.",
        "ocr_text": (
            "UNIVERSITY EXAM\n"
            "Q1: Explain binary search trees.\n"
            "Left subtree is smaller than root and right subtree is larger.\n"
            "Q2: Explain recursion base cases.\n"
            "Base case terminates recursion cleanly."
        ),
        "question_grades": q_grades,
        "flags": [],
        "processing_time_ms": 1234,
        "model_used": "glm-ocr + llama3.2:3b",
        "sha256_verification_hash": valid_hash,
    }
    (tmp_results / f"{SEEDED_JOB_ID}_grade.json").write_text(
        json.dumps(seeded_payload, indent=2), encoding="utf-8"
    )
    db_audit.register_paper_page(
        job_id=SEEDED_JOB_ID,
        page_num=1,
        image_path=str(img_path),
        width=600,
        height=800,
        db_path=tmp_db,
    )

    yield {
        "job_id": SEEDED_JOB_ID,
        "uploads": tmp_uploads,
        "results": tmp_results,
        "db_path": tmp_db,
        "image_path": img_path,
        "sha256_hash": valid_hash,
    }


@pytest.fixture
def seeded_paper(isolate_workspace):
    """Return metadata for the isolated seeded fixture paper."""
    return isolate_workspace
