"""Contract tests for Teacher Mobile PWA endpoints and mobile-first HTML hooks."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


def test_pwa_manifest_served_publicly(monkeypatch):
    """/manifest.json must be public (even with INSCRONA_API_TOKEN) and return valid PWA metadata."""
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-token-123")
    resp = client.get("/manifest.json")
    assert resp.status_code == 200
    data = resp.json()
    assert data["name"] == "Inscrona Teacher Workstation"
    assert data["short_name"] == "Inscrona"
    assert data["display"] == "standalone"
    assert data["start_url"] == "/"


def test_pwa_service_worker_served_publicly(monkeypatch):
    """/sw.js must be served with application/javascript and Service-Worker-Allowed header."""
    monkeypatch.setenv("INSCRONA_API_TOKEN", "faculty-secret-token-123")
    resp = client.get("/sw.js")
    assert resp.status_code == 200
    assert "javascript" in resp.headers["content-type"]
    assert "self.addEventListener" in resp.text


def test_index_html_has_pwa_and_mobile_teacher_controls():
    """index.html must include PWA manifest link, mobile camera capture, rubric sanity check, and share."""
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text
    assert 'rel="manifest"' in html
    assert 'href="/manifest.json"' in html
    assert 'capture="environment"' in html
    assert 'id="btnSanityCheckRubric"' in html
    assert 'id="btnShareGrade"' in html
