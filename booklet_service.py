"""booklet_service.py — Multi-page answer-booklet ingestion (TASK-103).

Normalizes each uploaded page to JPEG, persists it under uploads/, and
registers it in the paper_pages ledger (db_audit) for booklet navigation.

Design notes (per .agents/rules/python-fastapi.md):
- Pure service layer: no FastAPI imports; raises ValueError on bad input
  so route handlers map failures to HTTP codes.
- Synchronous PIL work; callers in async routes must use
  asyncio.to_thread (consistent with the OCR pipeline).
"""

import asyncio
import io
from pathlib import Path
from typing import Any, Dict, List

try:
    import pillow_heif  # noqa: F401 (registers HEIC opener as a side effect)
    pillow_heif.register_heif_opener()
except ImportError:
    pass

from PIL import Image

from db_audit import register_paper_page

UPLOAD_DIR = Path("./uploads")
JPEG_QUALITY = 90
MAX_LONGEST_EDGE = 2000


def _save_and_register_page(job_id: str, idx: int, raw: bytes) -> Dict[str, Any]:
    """Synchronously decode, resize (<=2000px), save JPEG, and register in SQLite."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    try:
        img = Image.open(io.BytesIO(raw))
        img.load()
    except Exception as exc:
        raise ValueError(f"Page {idx} is not a decodable image: {exc}")

    if img.mode != "RGB":
        img = img.convert("RGB")

    w, h = img.size
    if max(w, h) > MAX_LONGEST_EDGE:
        scale = MAX_LONGEST_EDGE / max(w, h)
        new_size = (max(1, int(w * scale)), max(1, int(h * scale)))
        img = img.resize(new_size, Image.LANCZOS)

    path = UPLOAD_DIR / f"{job_id}_p{idx}.jpg"
    img.save(path, "JPEG", quality=JPEG_QUALITY)

    register_paper_page(
        job_id=job_id,
        page_num=idx,
        image_path=str(path),
        width=img.width,
        height=img.height,
    )
    return {
        "page_num": idx,
        "image_path": str(path),
        "width": img.width,
        "height": img.height,
    }


async def process_booklet_images(job_id: str, files: list) -> List[Dict[str, Any]]:
    """Persist each uploaded page as uploads/{job_id}_p{page_num}.jpg.

    Pages are numbered from 1 in upload order, resized to <=2000px on the
    longest edge (GLM-OCR safety cap), registered via db_audit.register_paper_page,
    and returned as {"page_num": idx, "image_path": str, "width": int, "height": int}.

    Raises:
        ValueError: if files is empty or a page is not a decodable image.
    """
    if not files:
        raise ValueError("No files provided")

    pages: List[Dict[str, Any]] = []
    for idx, upload in enumerate(files, start=1):
        raw = await upload.read()
        if not raw:
            raise ValueError(f"Page {idx} is empty")
        page_meta = await asyncio.to_thread(_save_and_register_page, job_id, idx, raw)
        pages.append(page_meta)
    return pages


def _extract_pdf_pages_sync(job_id: str, pdf_bytes: bytes) -> List[Dict[str, Any]]:
    """Extract embedded images from a scanned PDF booklet via pypdf."""
    if not pdf_bytes:
        raise ValueError("Empty PDF uploaded")
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise ValueError(f"pypdf is required for PDF booklet ingestion: {exc}")

    try:
        reader = PdfReader(io.BytesIO(pdf_bytes))
    except Exception as exc:
        raise ValueError(f"Invalid PDF file: {exc}")

    if not reader.pages:
        raise ValueError("PDF contains no pages")

    pages: List[Dict[str, Any]] = []
    page_idx = 0
    for pdf_page in reader.pages:
        images = getattr(pdf_page, "images", None) or []
        # Select the primary (largest) embedded image per PDF page so 1 PDF page = 1 booklet page
        candidates = [getattr(img_file, "data", None) for img_file in images]
        candidates = [c for c in candidates if c]
        if not candidates:
            continue
        primary_data = max(candidates, key=len)
        page_idx += 1
        pages.append(_save_and_register_page(job_id, page_idx, primary_data))

    if not pages:
        raise ValueError("No extractable page images found in PDF")
    return pages


async def process_booklet_pdf(job_id: str, pdf_bytes: bytes) -> List[Dict[str, Any]]:
    """Ingest a multi-page scanned PDF booklet via pypdf in a worker thread."""
    return await asyncio.to_thread(_extract_pdf_pages_sync, job_id, pdf_bytes)
