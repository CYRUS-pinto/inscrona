"""tests/test_local_ocr.py — TASK-102: local/offline OCR adapter + endpoints.

Covers:
- probe_local_models offline handling (no unhandled exceptions)
- probe_local_models online shape (mocked /api/tags)
- GET /api/ocr/health schema (works whether Ollama is up or down)
- POST /api/ocr/extract shape (mocked Ollama) + 503 when engine is down
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import httpx
import pytest
from fastapi.testclient import TestClient

import local_ocr
import main

client = TestClient(main.app)


class _FakeResponse:
    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                f"mock {self.status_code}", request=None, response=None
            )


class _FakeTagsClient:
    """Mimics httpx.AsyncClient for GET /api/tags."""

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url):
        assert url.endswith("/api/tags")
        return _FakeResponse(
            {"models": [{"name": "glm-ocr:latest"}, {"name": "llama3.2:3b"}]}
        )

    async def post(self, url, json=None):
        raise AssertionError("probe must not POST")


class _FakeGenerateClient:
    """Mimics httpx.AsyncClient for POST /api/generate."""

    seen_payloads = []

    def __init__(self, *args, **kwargs):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def get(self, url):
        raise AssertionError("extraction must not GET")

    async def post(self, url, json=None):
        assert url.endswith("/api/generate")
        assert json["images"] == ["aGVsbG8="]
        assert json["stream"] is False
        assert json["model"] == local_ocr.LOCAL_OCR_MODEL
        type(self).seen_payloads.append(json)
        return _FakeResponse({"response": "line one\nline two"})


def test_probe_offline_graceful(monkeypatch):
    """Offline daemon (connection refused) must not raise."""
    monkeypatch.setattr(local_ocr, "LOCAL_OCR_HOST", "http://127.0.0.1:9")
    res = asyncio.run(local_ocr.probe_local_models())
    assert res == {"online": False, "models": [], "has_glm_ocr": False}


def test_probe_online_mocked(monkeypatch):
    """Mocked /api/tags with glm-ocr present."""
    monkeypatch.setattr(local_ocr.httpx, "AsyncClient", _FakeTagsClient)
    res = asyncio.run(local_ocr.probe_local_models())
    assert res["online"] is True
    assert "glm-ocr:latest" in res["models"]
    assert res["has_glm_ocr"] is True


def test_probe_online_without_glm_ocr(monkeypatch):
    """Mocked /api/tags without glm-ocr."""

    class _NoGlmClient(_FakeTagsClient):
        async def get(self, url):
            return _FakeResponse({"models": [{"name": "llama3.2:3b"}]})

    monkeypatch.setattr(local_ocr.httpx, "AsyncClient", _NoGlmClient)
    res = asyncio.run(local_ocr.probe_local_models())
    assert res["online"] is True
    assert res["has_glm_ocr"] is False


def test_api_ocr_health_schema(monkeypatch):
    """GET /api/ocr/health returns 200 with status/local/hardware shape (mocked, no live Ollama)."""
    monkeypatch.setattr(local_ocr.httpx, "AsyncClient", _FakeTagsClient)
    resp = client.get("/api/ocr/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    local = body["local"]
    assert local["online"] is True
    assert "glm-ocr:latest" in local["models"]
    assert local["has_glm_ocr"] is True
    assert isinstance(body["hardware"], dict)
    assert "gpu_type" in body["hardware"]

    # Also verify degraded status when Ollama is offline (mocked unreachable host)
    monkeypatch.undo()
    monkeypatch.setattr(local_ocr, "LOCAL_OCR_HOST", "http://127.0.0.1:9")
    resp_down = client.get("/api/ocr/health")
    assert resp_down.status_code == 200
    body_down = resp_down.json()
    assert body_down["status"] == "degraded"
    assert body_down["local"]["online"] is False


def test_extract_mocked_shape(monkeypatch):
    """POST /api/ocr/extract returns raw_text/model/latency_ms (mocked Ollama)."""
    _FakeGenerateClient.seen_payloads.clear()
    monkeypatch.setattr(local_ocr.httpx, "AsyncClient", _FakeGenerateClient)
    resp = client.post(
        "/api/ocr/extract",
        files={"file": ("tiny.png", b"hello", "image/png")},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["raw_text"] == "line one\nline two"
    assert body["model"] == local_ocr.LOCAL_OCR_MODEL
    assert isinstance(body["latency_ms"], (int, float))
    assert body["latency_ms"] >= 0
    assert "error" not in body


def test_extract_engine_down_503(monkeypatch):
    """Unreachable engine maps to HTTP 503, not a crash."""
    monkeypatch.setattr(local_ocr, "LOCAL_OCR_HOST", "http://127.0.0.1:9")
    resp = client.post(
        "/api/ocr/extract",
        files={"file": ("tiny.png", b"hello", "image/png")},
    )
    assert resp.status_code == 503
    assert "unavailable" in resp.json()["detail"]


def test_extract_empty_file_rejected():
    """Empty upload is a 400, never forwarded to the engine."""
    resp = client.post("/api/ocr/extract", files={"file": ("empty.png", b"")})
    assert resp.status_code == 400
