"""Failing-first contract witness tests for Exam Templates UI wiring in templates/index.html."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient

import main

client = TestClient(main.app)


def test_templates_ui_controls_present_in_workstation():
    """Workstation HTML must expose template selector, save, and delete controls wired to /api/templates."""
    resp = client.get("/")
    assert resp.status_code == 200
    html = resp.text

    for element_id in (
        'id="templateSelect"',
        'id="btnSaveTemplate"',
        'id="btnDeleteTemplate"',
    ):
        assert element_id in html, f"Missing {element_id} in templates/index.html"

    assert "/api/templates" in html, "Missing /api/templates fetch wiring in templates/index.html"
