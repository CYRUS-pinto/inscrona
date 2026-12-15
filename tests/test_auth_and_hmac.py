"""Failing-first contract witness tests for Option 1:
- Single-faculty bearer auth (INSCRONA_API_TOKEN) gating /grade*, /results*, /analytics/*, /hardware, /api/*, /ws/*
- Public routes / and /health remain accessible without auth
- POST /api/pair (not GET) unblocks pairing token minting using INSCRONA_API_TOKEN
- HMAC-SHA256 grade slip signing keyed by INSCRONA_HMAC_SECRET
"""

import hashlib
import hmac
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import db_audit
import main
from tests.conftest import SEEDED_JOB_ID

client = TestClient(main.app)


def test_public_routes_open_even_when_api_token_configured(monkeypatch):
    """GET / and GET /health must remain accessible when INSCRONA_API_TOKEN is set."""
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-token-123")
    assert client.get("/").status_code == 200
    assert client.get("/health").status_code == 200


def test_protected_routes_reject_unauthenticated_when_token_set(monkeypatch):
    """All protected endpoints must return 401 when INSCRONA_API_TOKEN is set and no token is sent."""
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-token-123")

    protected_gets = [
        "/results",
        f"/results/{SEEDED_JOB_ID}",
        f"/results/{SEEDED_JOB_ID}/verify-hash",
        f"/results/{SEEDED_JOB_ID}/audit-log",
        f"/results/{SEEDED_JOB_ID}/report",
        "/analytics/summary",
        "/hardware",
        "/api/ocr/health",
    ]
    for path in protected_gets:
        resp = client.get(path)
        assert resp.status_code == 401, f"Expected 401 on GET {path}, got {resp.status_code}"

    # Wrong token must also be rejected
    bad_headers = {"Authorization": "Bearer wrong-token"}
    assert client.get("/results", headers=bad_headers).status_code == 401
    assert client.post(f"/results/{SEEDED_JOB_ID}/approve", headers=bad_headers).status_code == 401
    assert client.post("/api/booklet/upload", headers=bad_headers).status_code == 401

    # Valid bearer token must succeed
    good_headers = {"Authorization": "Bearer faculty-secret-token-123"}
    assert client.get("/results", headers=good_headers).status_code == 200
    assert client.get("/analytics/summary", headers=good_headers).status_code == 200
    assert client.get(f"/results/{SEEDED_JOB_ID}/verify-hash", headers=good_headers).status_code == 200

    # Query-param ?token= works for browser image/report/download routes
    assert client.get(f"/results/{SEEDED_JOB_ID}/report?token=faculty-secret-token-123").status_code == 200


def test_post_api_pair_mints_working_token_and_get_is_not_allowed(monkeypatch):
    """POST /api/pair (using INSCRONA_API_TOKEN) mints a pairing token accepted by /results & /api/health."""
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-token-123")
    main.PAIRING_TOKENS.clear()

    # Old GET /api/pair must not be accepted (405 Method Not Allowed)
    assert client.get("/api/pair").status_code == 405

    # Unauthenticated POST /api/pair must fail with 401
    assert client.post("/api/pair", json={"base_url": "http://127.0.0.1:8000"}).status_code == 401

    # Authenticated POST /api/pair succeeds and mints a usable pairing token
    resp = client.post(
        "/api/pair",
        json={"base_url": "http://127.0.0.1:8000"},
        headers={"Authorization": "Bearer faculty-secret-token-123"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    minted = data["token"]
    assert minted in main.PAIRING_TOKENS

    # Minted pairing token authenticates protected routes
    pair_headers = {"Authorization": f"Bearer {minted}"}
    assert client.get("/results", headers=pair_headers).status_code == 200


def test_grade_slip_signing_uses_hmac_sha256_env_secret(monkeypatch):
    """compute_grade_slip_sha256 must compute HMAC-SHA256 keyed by INSCRONA_HMAC_SECRET."""
    monkeypatch.setenv("INSCRONA_HMAC_SECRET", "secret-alpha-2026")
    h1 = db_audit.compute_grade_slip_sha256("job1", "1MS22CS001", 18.0, 20.0, [])

    monkeypatch.setenv("INSCRONA_HMAC_SECRET", "secret-beta-2026")
    h2 = db_audit.compute_grade_slip_sha256("job1", "1MS22CS001", 18.0, 20.0, [])

    assert len(h1) == 64
    assert len(h2) == 64
    assert h1 != h2, "Digest must change when INSCRONA_HMAC_SECRET changes"

    # Verify exact HMAC-SHA256 construction
    expected_payload = "job1|1MS22CS001|18.00|20.00|"
    expected = hmac.new(b"secret-beta-2026", expected_payload.encode("utf-8"), hashlib.sha256).hexdigest()
    assert h2 == expected
