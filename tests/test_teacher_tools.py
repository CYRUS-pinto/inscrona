import sys, os
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient
import main

client = TestClient(main.app)

def test_export_csv_enhanced():
    resp = client.get("/results/export.csv")
    assert resp.status_code == 200
    assert "text/csv" in resp.headers["content-type"]
    text = resp.text
    header = text.splitlines()[0]
    assert "reg_no" in header
    assert "student_name" in header
    assert "total_marks" in header
    assert "percentage" in header
    assert "letter_grade" in header

def test_override_and_report_flow():
    results_resp = client.get("/results")
    assert results_resp.status_code == 200
    results = results_resp.json().get("results", [])
    if not results:
        return
    
    test_job = results[0]["job_id"]
    
    # Test GET report
    report_resp = client.get(f"/results/{test_job}/report")
    assert report_resp.status_code == 200
    assert "Inscrona Grade Slip" in report_resp.text
    assert "window.print()" in report_resp.text
    
    # Test POST override
    override_payload = {
        "feedback": "Teacher verified: exceptional presentation and accurate formula proof.",
        "student_name": "Test Student A",
        "total_marks": 18.0,
        "max_total_marks": 20.0
    }
    over_resp = client.post(f"/results/{test_job}/override", json=override_payload)
    assert over_resp.status_code == 200
    data = over_resp.json()
    assert data["status"] == "ok"
    assert data["result"]["total_marks"] == 18.0
    assert data["result"]["percentage"] == 90.0
    assert data["result"]["student_name"] == "Test Student A"
    assert "teacher_overridden" in data["result"]["flags"]
