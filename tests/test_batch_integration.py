"""Phase B integration tests:
1. Batch grading persists canonical results/{job_id}_grade.json so papers appear in
   GET /results, GET /analytics/summary, and pass GET /results/{job_id}/verify-hash.
2. Multi-page booklet grading (POST /api/booklet/{job_id}/grade) runs Phase 1 OCR across
   all pages (keep_alive=0 on last page), stitches pages, runs Phase 2 holistic grading
   with deterministic choice rules, and persists signed results.
"""

import asyncio
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient
from PIL import Image

import main

_REAL_PROCESS_PHASE2 = main._process_phase2_grading
client = TestClient(main.app)


def _jpeg_bytes(color=(230, 230, 230)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (600, 800), color).save(buf, format="JPEG")
    return buf.getvalue()


def test_batch_grading_persists_to_workstation_queue_and_verifies(monkeypatch):
    """_process_phase2_grading must persist results/{job_id}_grade.json with valid SHA-256."""
    img_path = main.UPLOAD_DIR / "batchjob01.jpg"
    img_path.write_bytes(_jpeg_bytes())

    async def _run():
        batch_id = await main.batch_mgr.create_batch(
            [{"job_id": "batchjob01", "filename": "p1.jpg", "file_path": str(img_path)}],
            rubric="Grade out of 20",
            engine="local",
        )
        await main.batch_mgr.update_paper_ocr(
            "batchjob01",
            "Registration No: 1MS22CS101\nQ1. BFS uses a FIFO queue to explore level by level.\n",
        )

        def fake_ollama(model, prompt, **kwargs):
            if not prompt:
                return ""
            return json.dumps({
                "total_marks": 99.0,  # deliberately wrong to test deterministic math
                "max_total_marks": 20.0,
                "percentage": 100.0,
                "overall_confidence": 0.9,
                "confidence_level": "high",
                "feedback": "Correct BFS explanation.",
                "question_grades": [
                    {"question_id": "Q1", "marks_awarded": 16.0, "max_marks": 20.0, "confidence": 0.9, "feedback": "Good"}
                ],
            })

        monkeypatch.setattr(main, "_ollama_generate", fake_ollama)
        await _REAL_PROCESS_PHASE2(batch_id, "Grade out of 20")

    asyncio.run(_run())

    # Paper must now appear in GET /results
    res_list = client.get("/results").json()["results"]
    found = [r for r in res_list if r["job_id"] == "batchjob01"]
    assert len(found) == 1
    assert found[0]["total_marks"] == 16.0
    assert found[0]["max_total_marks"] == 20.0
    assert found[0]["percentage"] == 80.0

    # SHA-256 verification must pass
    vh = client.get("/results/batchjob01/verify-hash")
    assert vh.status_code == 200
    assert vh.json()["verified"] is True


def test_booklet_multi_page_grade_end_to_end(monkeypatch):
    """POST /api/booklet/{job_id}/grade OCRs all pages sequentially, stitches, and grades."""
    up = client.post(
        "/api/booklet/upload",
        data={"job_id": "booklet_e2e_1"},
        files=[
            ("files", ("p1.jpg", _jpeg_bytes((240, 240, 240)), "image/jpeg")),
            ("files", ("p2.jpg", _jpeg_bytes((235, 235, 235)), "image/jpeg")),
        ],
    )
    assert up.status_code == 200
    assert up.json()["total_pages"] == 2

    calls = []

    def fake_ollama(model, prompt, **kwargs):
        calls.append((model, kwargs.get("keep_alive"), prompt))
        if model == main.LOCAL_OCR_MODEL:
            idx = sum(1 for m, _, _ in calls if m == main.LOCAL_OCR_MODEL)
            return f"Q{idx}. Detailed answer content for question {idx} with clear derivation."
        return json.dumps({
            "total_marks": 15.0,
            "max_total_marks": 20.0,
            "percentage": 75.0,
            "overall_confidence": 0.87,
            "confidence_level": "high",
            "feedback": "Good 2-page booklet.",
            "question_grades": [
                {"question_id": "Q1", "marks_awarded": 7.0, "max_marks": 10.0, "confidence": 0.85, "feedback": "Solid"},
                {"question_id": "Q2", "marks_awarded": 9.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "Strong"},
            ],
        })

    monkeypatch.setattr(main, "_ollama_generate", fake_ollama)

    resp = client.post(
        "/api/booklet/booklet_e2e_1/grade",
        data={"rubric": "Grade out of 20", "choice_rule": "best_1_of_2"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Phase 1 OCR called twice (keep_alive=300 then keep_alive=0), Phase 2 called once (keep_alive=0)
    ocr_calls = [(m, ka) for m, ka, _ in calls if m == main.LOCAL_OCR_MODEL]
    assert ocr_calls == [(main.LOCAL_OCR_MODEL, 300), (main.LOCAL_OCR_MODEL, 0)]
    grade_calls = [(m, ka, p) for m, ka, p in calls if m == main.LOCAL_GRADING_MODEL]
    assert len(grade_calls) == 1
    assert grade_calls[0][1] == 0
    assert "[Page 1]" in grade_calls[0][2] and "[Page 2]" in grade_calls[0][2]

    # Choice rule best_1_of_2 selects Q2 (9.0/10.0 = 90.0%)
    assert body["total_marks"] == 9.0
    assert body["max_total_marks"] == 10.0
    assert body["percentage"] == 90.0
    assert "multi_page_booklet" in body["flags"]

    # Signed result persists & verifies
    vh = client.get("/results/booklet_e2e_1/verify-hash")
    assert vh.status_code == 200
    assert vh.json()["verified"] is True
