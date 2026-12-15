"""Colab fallback contract tests — mocked, real pytest assertions, fast & isolated."""
import asyncio
import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient

import main


def test_normalize_legacy():
    assert callable(main._load_dotenv)
    out = asyncio.run(main._normalize_colab_result({
        "marks": 7,
        "confidence": 0.8,
        "feedback": "Good.",
        "ocr_text": "Q1 text",
    }))
    assert out["total_marks"] == 7
    assert out["overall_confidence"] == 0.8
    assert out["confidence_level"] == "high"
    assert out["max_total_marks"] == 10
    assert "colab_legacy_schema" in out["flags"]
    assert out["fallback_used"] is True
    assert out["ocr_text"] == "Q1 text"


def test_normalize_bands():
    low = asyncio.run(main._normalize_colab_result({"marks": 2, "confidence": 0.2}))
    mid = asyncio.run(main._normalize_colab_result({"marks": 5, "confidence": 0.5}))
    assert low["confidence_level"] == "low"
    assert mid["confidence_level"] == "medium"
    bad = asyncio.run(main._normalize_colab_result({"marks": 1, "confidence": "85%"}))
    assert bad["overall_confidence"] == 0.5


def test_normalize_passthrough():
    src = {"total_marks": 8, "overall_confidence": 0.9, "feedback": "x"}
    out = asyncio.run(main._normalize_colab_result(dict(src)))
    assert out["total_marks"] == 8
    assert out["overall_confidence"] == 0.9
    assert "colab_legacy_schema" not in out["flags"]
    with pytest.raises(ValueError):
        asyncio.run(main._normalize_colab_result("nope"))


def test_dotenv_loader():
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / ".env"
        p.write_text(
            "# comment\nINSCROMA_TEST_KEY=hello123\nQUOTED='a b'\n"
            "EMPTY=\nNOEQUALS\n",
            encoding="utf-8",
        )
        os.environ.pop("INSCROMA_TEST_KEY", None)
        main._load_dotenv(str(p))
        assert os.getenv("INSCROMA_TEST_KEY") == "hello123"
        assert os.getenv("QUOTED") == "a b"
        os.environ["INSCROMA_TEST_KEY"] = "keep"
        main._load_dotenv(str(p))
        assert os.getenv("INSCROMA_TEST_KEY") == "keep"
        for k in ("INSCROMA_TEST_KEY", "QUOTED", "EMPTY"):
            os.environ.pop(k, None)
    main._load_dotenv("/nonexistent/path/.env")  # must not raise


def test_fallback_no_colab(monkeypatch):
    def boom(*a, **k):
        raise ConnectionError("ollama down")

    monkeypatch.setattr(main, "_ollama_generate", boom)
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "")
    with pytest.raises(RuntimeError, match="Local inference failed"):
        asyncio.run(main._grade_with_fallback("aGk=", "rubric", "testjob"))


CANNED_GRADE_JSON = json.dumps({
    "total_marks": 8,
    "max_total_marks": 10,
    "percentage": 80.0,
    "overall_confidence": 0.8,
    "confidence_level": "high",
    "feedback": "mocked ok",
})


def _fake_local_ok(model, *a, **k):
    if model == "glm-ocr":
        return "Mocked OCR transcript with enough characters to pass quality gates."
    return CANNED_GRADE_JSON


async def _healthy():
    return True


async def _dead():
    return False


async def _fake_colab_ok(image_b64, rubric, question_paper="", qp_file_bytes=None, **kwargs):
    return {
        "marks": 9,
        "confidence": 0.9,
        "feedback": "burst ok",
        "ocr_text": "burst ocr text",
    }


def test_routing_matrix(monkeypatch):
    monkeypatch.setattr(main, "_ollama_generate", _fake_local_ok)
    monkeypatch.setattr(main, "_colab_healthy", _healthy)
    monkeypatch.setattr(main, "_colab_grade_endpoint", _fake_colab_ok)
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "http://mocked-colab/")

    # (a) default: local-first, no burst flags
    r = asyncio.run(main._grade_with_fallback("aGk=", "r", "jA"))
    assert r["fallback_used"] is False
    assert "burst_unavailable" not in r.get("flags", [])

    # (b) burst + healthy colab: colab primary
    r = asyncio.run(main._grade_with_fallback("aGk=", "r", "jB", burst=True))
    assert r["total_marks"] == 9
    assert "Colab" in r.get("model_used", "")
    gr = main.GradeResult(**{"job_id": "jB", "processing_time_ms": 1, "percentage": 90.0, **r})
    assert gr.total_marks == 9

    # (c) burst + dead colab: local + burst_unavailable flag (never 500)
    monkeypatch.setattr(main, "_colab_healthy", _dead)
    r = asyncio.run(main._grade_with_fallback("aGk=", "r", "jC", burst=True))
    assert r["fallback_used"] is False
    assert "burst_unavailable" in r.get("flags", [])


def test_health_timeout_fast(monkeypatch):
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "http://10.255.255.1/")
    monkeypatch.setattr(main, "COLAB_HEALTH_TIMEOUT_S", 1)
    t0 = time.perf_counter()
    ok = asyncio.run(main._colab_healthy())
    dt = time.perf_counter() - t0
    assert ok is False
    assert dt < 5


def test_overlap_not_serialized(monkeypatch):
    """Two concurrent jobs should overlap (2x0.15s = ~0.3s) rather than serialize (4x0.15s = 0.6s)."""
    def slow(model, *a, **k):
        time.sleep(0.15)
        return "slow ocr text here" if model == "glm-ocr" else CANNED_GRADE_JSON

    monkeypatch.setattr(main, "_ollama_generate", slow)

    async def both():
        return await asyncio.gather(
            main._grade_with_fallback("aGk=", "r", "jobA"),
            main._grade_with_fallback("aGk=", "r", "jobB"),
        )

    t0 = time.perf_counter()
    out = asyncio.run(both())
    dt = time.perf_counter() - t0
    assert dt < 0.55, f"Expected overlapped execution < 0.55s, got {dt:.2f}s"
    assert out[0]["total_marks"] == 8
    assert out[1]["total_marks"] == 8


def test_breaker_transitions():
    main._breaker_reset()
    assert main._breaker_allows() is True
    main._breaker_failure()
    main._breaker_failure()
    assert main._colab_breaker["state"] == "CLOSED"
    opened = main._breaker_failure()
    assert opened is True
    assert main._breaker_allows() is False
    main._colab_breaker["opened_at"] -= 61
    assert main._breaker_allows() is True
    assert main._colab_breaker["state"] == "HALF-OPEN"
    main._breaker_success()
    assert main._colab_breaker["state"] == "CLOSED"
    assert main._colab_breaker["failures"] == 0


def test_breaker_open_instant_skip(monkeypatch):
    main._breaker_reset()
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "http://mocked-colab/")
    monkeypatch.setattr(main, "_ollama_generate", _fake_local_ok)
    monkeypatch.setattr(main, "_colab_healthy", _healthy)

    def must_not_run(*a, **k):
        raise AssertionError("Colab must be skipped while breaker OPEN")

    monkeypatch.setattr(main, "_colab_grade_endpoint", must_not_run)
    main._breaker_failure()
    main._breaker_failure()
    main._breaker_failure()

    r = asyncio.run(main._grade_with_fallback("aGk=", "r", "jD", burst=True))
    flags = r.get("flags", [])
    assert r["fallback_used"] is False
    assert "burst_unavailable" in flags
    assert "colab_circuit_open" in flags


def test_warm_prime_and_unload(monkeypatch):
    calls = {"healthy": 0, "unload": 0, "endpoint": 0}
    main._breaker_reset()
    monkeypatch.setattr(main, "_ollama_generate", _fake_local_ok)
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "http://mocked-colab/")

    async def counting_healthy():
        calls["healthy"] += 1
        return True

    async def counting_ep(image_b64, rubric, question_paper="", qp_file_bytes=None, **kwargs):
        calls["endpoint"] += 1
        return await _fake_colab_ok(image_b64, rubric, question_paper=question_paper, qp_file_bytes=qp_file_bytes)

    async def counting_unload():
        calls["unload"] += 1

    monkeypatch.setattr(main, "_colab_healthy", counting_healthy)
    monkeypatch.setattr(main, "_colab_grade_endpoint", counting_ep)
    monkeypatch.setattr(main, "_colab_unload_models", counting_unload)

    r = asyncio.run(main._grade_with_fallback("aGk=", "r", "jE", burst=True, warm=True))
    assert calls["healthy"] >= 2
    assert calls["endpoint"] == 1
    assert calls["unload"] == 1
    assert "warmed" in r.get("flags", [])
    assert "Colab" in r.get("model_used", "")
    assert r["total_marks"] == 9


def test_local_failure_breaker_open(monkeypatch):
    main._breaker_reset()
    main._breaker_failure()
    main._breaker_failure()
    main._breaker_failure()

    def boom(*a, **k):
        raise ConnectionError("ollama down")

    def must_not_run(*a, **k):
        raise AssertionError("Colab must be skipped while breaker OPEN")

    monkeypatch.setattr(main, "_ollama_generate", boom)
    monkeypatch.setattr(main, "_colab_grade_endpoint", must_not_run)
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "http://mocked-colab/")

    with pytest.raises(RuntimeError, match="circuit OPEN"):
        asyncio.run(main._grade_with_fallback("aGk=", "r", "jF", burst=True))


def test_health_mode_field(monkeypatch):
    main._breaker_reset()
    monkeypatch.setattr(main, "COLAB_INFERENCE_URL", "")
    c = TestClient(main.app)
    r = c.get("/health")
    body = r.json()
    assert r.status_code == 200
    assert body.get("mode") == "local-only"
    assert body.get("colab_circuit_open") is False

    main._breaker_failure()
    main._breaker_failure()
    main._breaker_failure()
    body = c.get("/health").json()
    assert body.get("colab_circuit_open") is True
    assert body.get("mode") == "local-only"
