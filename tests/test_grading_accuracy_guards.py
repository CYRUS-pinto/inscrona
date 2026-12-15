"""Failing-first Phase A contract tests for Inscrona grading accuracy, OCR anti-loop,
deterministic choice rules, RGBA image normalization, and audit/analytics integrity.
"""

import asyncio
import io
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient
from PIL import Image

import blocks
import local_ocr
import main
import start_worker
from tests.conftest import SEEDED_JOB_ID

client = TestClient(main.app)


def _make_png_bytes(size=(1600, 1200), mode="RGBA", color=(240, 240, 240, 255)) -> bytes:
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, format="PNG")
    return buf.getvalue()


def test_generic_ocr_loop_truncation():
    """clean_duplicate_ocr_loops must detect and truncate generic repeated blocks (>=3 repeats)."""
    good_head = "Q1. Binary search runs in O(log n) time.\nQ2. Merge sort uses divide and conquer.\n"
    loop_line = "The time complexity is O(n log n) in all cases.\n"
    raw = good_head + (loop_line * 12)
    cleaned = blocks.clean_duplicate_ocr_loops(raw)
    assert "Binary search" in cleaned
    assert cleaned.count("The time complexity is O(n log n) in all cases.") <= 2


def test_ocr_quality_gate_short_circuits_without_calling_grader(monkeypatch):
    """When OCR returns boilerplate failure text, _grade_with_fallback must NOT call llama3.2:3b."""
    calls = []

    def fake_ollama(model, prompt, **kwargs):
        calls.append(model)
        if model == main.LOCAL_OCR_MODEL:
            return "No text is present in this image. [Diagram: description]"
        raise AssertionError("Grading LLM must not be called when OCR fails quality gate")

    monkeypatch.setattr(main, "_ollama_generate", fake_ollama)
    out = asyncio.run(
        main._grade_with_fallback("aGVsbG8=", "Grade 0-20", "gate_job_1", burst=False)
    )
    assert calls == [main.LOCAL_OCR_MODEL]
    assert out["total_marks"] == 0.0
    assert out["overall_confidence"] == 0.0
    assert out["confidence_level"] == "low"
    assert "ocr_failed" in out["flags"]
    assert "needs_review" in out["flags"]


def test_deterministic_choice_rule_best_n_of_m():
    """apply_choice_rule must deterministically select top N questions and compute totals."""
    q_grades = [
        {"question_id": "Q1", "marks_awarded": 8.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "Good"},
        {"question_id": "Q2", "marks_awarded": 3.0, "max_marks": 10.0, "confidence": 0.8, "feedback": "Weak"},
        {"question_id": "Q3", "marks_awarded": 9.0, "max_marks": 10.0, "confidence": 0.95, "feedback": "Great"},
    ]
    res = main.apply_choice_rule(q_grades, choice_rule="best_2_of_3")
    assert res["total_marks"] == 17.0
    assert res["max_total_marks"] == 20.0
    assert res["percentage"] == 85.0
    assert res["choice_rule"] == "best_2_of_3"
    by_id = {q["question_id"]: q for q in res["question_grades"]}
    assert by_id["Q2"]["is_optional"] is True
    assert by_id["Q1"]["is_optional"] is False
    assert by_id["Q3"]["is_optional"] is False

    all_res = main.apply_choice_rule(q_grades, choice_rule="all_compulsory")
    assert all_res["total_marks"] == 20.0
    assert all_res["max_total_marks"] == 30.0
    assert all_res["percentage"] == 66.7


def test_grade_forwards_question_paper_and_reconciles_math(monkeypatch):
    """POST /grade must pass question_paper into local grading prompt and reconcile LLM math."""
    seen_prompts = []

    def fake_ollama(model, prompt, **kwargs):
        seen_prompts.append((model, prompt, kwargs))
        if model == main.LOCAL_OCR_MODEL:
            return (
                "Registration No: 1MS22CS099\n"
                "Name: Priya Nair\n"
                "Q1. Dijkstra uses a min-priority queue for non-negative edge weights.\n"
                "Q2. QuickSort worst-case is O(n^2) when pivot is smallest or largest.\n"
            )
        # Deliberately wrong total_marks (99.0) vs question sum (15.0 / 20.0)
        return json.dumps({
            "total_marks": 99.0,
            "max_total_marks": 20.0,
            "percentage": 100.0,
            "overall_confidence": 0.88,
            "confidence_level": "high",
            "feedback": "Solid explanations.",
            "question_grades": [
                {"question_id": "Q1", "marks_awarded": 8.0, "max_marks": 10.0, "confidence": 0.9, "feedback": "Accurate"},
                {"question_id": "Q2", "marks_awarded": 7.0, "max_marks": 10.0, "confidence": 0.85, "feedback": "Good"},
            ],
        })

    monkeypatch.setattr(main, "_ollama_generate", fake_ollama)

    img_bytes = _make_png_bytes(size=(1600, 1200), mode="RGBA")
    resp = client.post(
        "/grade",
        files={"file": ("sheet.png", img_bytes, "image/png")},
        data={
            "rubric": "Grade out of 20",
            "question_paper": "Q1 (10m): Explain Dijkstra. Q2 (10m): Explain QuickSort worst case.",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Deterministic reconciliation overrides LLM's 99.0 -> 15.0 / 20.0 (75.0%)
    assert body["total_marks"] == 15.0
    assert body["max_total_marks"] == 20.0
    assert body["percentage"] == 75.0

    # Local grading prompt received the question paper text
    grading_prompts = [p for m, p, _ in seen_prompts if m == main.LOCAL_GRADING_MODEL]
    assert len(grading_prompts) == 1
    assert "Explain Dijkstra" in grading_prompts[0]

    # OCR call used anti-loop options
    ocr_kwargs = [kw for m, _, kw in seen_prompts if m == main.LOCAL_OCR_MODEL][0]
    assert ocr_kwargs.get("keep_alive") == 0

    # No duplicate counting in /results or /analytics/summary from reg_no alias
    list_resp = client.get("/results").json()["results"]
    matching = [r for r in list_resp if r.get("reg_no") == "1MS22CS099"]
    assert len(matching) == 1

    # Verify hash succeeds on returned job_id
    vh = client.get(f"/results/{body['job_id']}/verify-hash")
    assert vh.status_code == 200
    assert vh.json()["verified"] is True


def test_local_ocr_extract_sends_keep_alive_and_anti_loop(monkeypatch):
    """local_ocr._post_generate must include keep_alive=0 and anti-loop options."""
    captured = []

    class _FakeResp:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"response": "Q1. Extracted line"}

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *exc):
            return False

        async def post(self, url, json=None):
            captured.append(json)
            return _FakeResp()

    monkeypatch.setattr(local_ocr.httpx, "AsyncClient", _FakeClient)
    out = asyncio.run(local_ocr.run_local_ocr_extraction("aGVsbG8="))
    assert out["raw_text"] == "Q1. Extracted line"
    assert len(captured) == 1
    payload = captured[0]
    assert payload.get("keep_alive") == 0
    opts = payload.get("options", {})
    assert opts.get("repeat_penalty", 0) >= 1.1
    assert opts.get("temperature") == 0.0
    assert opts.get("num_ctx") == local_ocr.LOCAL_OCR_NUM_CTX
    assert opts.get("num_predict") == 1024
    assert isinstance(opts.get("stop"), list) and len(opts["stop"]) > 0


def test_approve_result_persists_sha256_hash():
    """POST /results/{job_id}/approve must persist sha256_verification_hash on disk."""
    # Remove hash from seeded file to prove approve writes/refreshes it
    p = main.RESULT_DIR / f"{SEEDED_JOB_ID}_grade.json"
    d = json.loads(p.read_text(encoding="utf-8"))
    d.pop("sha256_verification_hash", None)
    p.write_text(json.dumps(d, indent=2), encoding="utf-8")

    resp = client.post(f"/results/{SEEDED_JOB_ID}/approve")
    assert resp.status_code == 200
    vh = client.get(f"/results/{SEEDED_JOB_ID}/verify-hash")
    assert vh.status_code == 200
    assert vh.json()["verified"] is True


def test_analytics_summary_legacy_flat_v1_percentage_fallback():
    """Legacy flat_v1 JSONs without 'percentage' must derive pct from marks/max_marks, not 0% F."""
    # Clear seeded paper so analytics only sees our legacy v1 file
    for f in main.RESULT_DIR.glob("*_grade.json"):
        f.unlink()

    legacy = {
        "job_id": "legacy001",
        "marks": 8.0,
        "max_marks": 10.0,
        "confidence": 0.85,
        "feedback": "Good legacy answer",
    }
    (main.RESULT_DIR / "legacy001_grade.json").write_text(json.dumps(legacy), encoding="utf-8")

    resp = client.get("/analytics/summary")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_papers"] == 1
    assert body["class_average_pct"] == 80.0
    assert body["pass_rate_pct"] == 100.0
    assert body["grade_distribution"]["A"] == 1
    assert body["grade_distribution"]["F"] == 0


def test_start_worker_has_unload_endpoint(monkeypatch):
    """start_worker.create_app() must expose POST /unload returning 200 OK."""
    called = []

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"done": True}

    def fake_post(url, json=None, timeout=None):
        called.append((url, json))
        return _FakeResp()

    monkeypatch.setattr(start_worker.requests, "post", fake_post)
    worker_app = start_worker.create_app()
    worker_client = TestClient(worker_app)
    resp = worker_client.post("/unload")
    assert resp.status_code == 200
    assert resp.json()["status"] == "ok"
    assert any(j.get("keep_alive") == 0 for _, j in called)
