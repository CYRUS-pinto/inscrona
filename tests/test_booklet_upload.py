"""tests/test_booklet_upload.py — TASK-103: multi-page booklet batch uploader.

Covers:
- Single-image upload (200, total_pages == 1)
- Three-image upload (200, total_pages == 3, page_nums 1..3)
- GET /results/{job_id}/pages reflects the 3 registered pages
- Empty upload maps to HTTP 400 (not 422)
"""
import io
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from fastapi.testclient import TestClient
from PIL import Image

import main

client = TestClient(main.app)


def _jpeg_bytes(color=(200, 30, 30), size=(64, 80)):
    img = Image.new("RGB", size, color)
    buf = io.BytesIO()
    img.save(buf, "JPEG")
    return buf.getvalue()


def test_upload_single_image():
    """One page -> total_pages == 1 with page_num 1 and real dimensions."""
    resp = client.post(
        "/api/booklet/upload",
        data={"job_id": "testbooklet1"},
        files=[("files", ("p1.jpg", _jpeg_bytes(), "image/jpeg"))],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["job_id"] == "testbooklet1"
    assert body["total_pages"] == 1
    assert len(body["pages"]) == 1
    page = body["pages"][0]
    assert page["page_num"] == 1
    assert page["width"] == 64
    assert page["height"] == 80
    assert Path(page["image_path"]).exists()


def test_upload_three_images_and_pages_endpoint():
    """Three pages -> total_pages == 3, page_nums 1/2/3, ledger readable."""
    files = [
        ("files", (f"p{i}.jpg", _jpeg_bytes(color=(20 * i, 30, 40)), "image/jpeg"))
        for i in (1, 2, 3)
    ]
    resp = client.post(
        "/api/booklet/upload", data={"job_id": "testbooklet3"}, files=files
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_pages"] == 3
    assert [p["page_num"] for p in body["pages"]] == [1, 2, 3]

    pages_resp = client.get("/results/testbooklet3/pages")
    assert pages_resp.status_code == 200
    pages_body = pages_resp.json()
    assert pages_body["job_id"] == "testbooklet3"
    assert pages_body["total_pages"] == 3
    assert [p["page_num"] for p in pages_body["pages"]] == [1, 2, 3]


def test_upload_generates_job_id_when_missing():
    """No job_id supplied -> server mints a 12-hex id and still registers."""
    resp = client.post(
        "/api/booklet/upload",
        files=[("files", ("p1.jpg", _jpeg_bytes(), "image/jpeg"))],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["job_id"]) == 12
    assert body["total_pages"] == 1


def test_empty_upload_returns_400():
    """No file parts at all -> HTTP 400 with the contract message."""
    resp = client.post("/api/booklet/upload", data={"job_id": "testbookletempty"})
    assert resp.status_code == 400
    assert resp.json()["detail"] == "No files provided"


def test_corrupt_image_returns_400():
    """Undecodable bytes -> HTTP 400, never a 500."""
    resp = client.post(
        "/api/booklet/upload",
        data={"job_id": "testbookletbad"},
        files=[("files", ("bad.jpg", b"not-an-image-at-all", "image/jpeg"))],
    )
    assert resp.status_code == 400
