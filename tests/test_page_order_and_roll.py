"""Failing-first contract witness tests for P3: Auto Page Ordering & Roll Number Mismatch Flag."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

import blocks


def test_detect_page_number_variants():
    """detect_page_number extracts written/printed page numbers from OCR text."""
    assert blocks.detect_page_number("Page 2 of 4\nQ3. Explain Dijkstra") == 2
    assert blocks.detect_page_number("Pg. 3\nContinued from previous") == 3
    assert blocks.detect_page_number("Q1. Answer text\n- 1 -") == 1
    assert blocks.detect_page_number("Q1. Explain binary trees with no page label.") is None
    assert blocks.detect_page_number("") is None


def test_order_pages_by_ocr_reorders_out_of_order_booklet():
    """Out-of-order booklet pages are automatically reordered using detected page numbers."""
    pages = [
        {"page_num": 1, "ocr_text": "Page 3 of 3\nQ5. Final proof"},
        {"page_num": 2, "ocr_text": "Page 1 of 3\nQ1. Definition"},
        {"page_num": 3, "ocr_text": "Page 2 of 3\nQ3. Complexity"},
    ]
    res = blocks.order_pages_by_ocr(pages)
    assert res["reordered"] is True
    assert [p["ocr_text"].splitlines()[0] for p in res["pages"]] == [
        "Page 1 of 3",
        "Page 2 of 3",
        "Page 3 of 3",
    ]

    # Already ordered -> reordered is False
    already = [
        {"page_num": 1, "ocr_text": "Page 1 of 2\nA"},
        {"page_num": 2, "ocr_text": "Page 2 of 2\nB"},
    ]
    res2 = blocks.order_pages_by_ocr(already)
    assert res2["reordered"] is False


def test_check_roll_number_mismatch():
    """Flags when OCR header roll number differs from submitted roll number."""
    ocr = "UNIVERSITY EXAM\nReg No: 1MS22CS045\nName: Alice\nQ1. Answer"
    same = blocks.check_roll_number_mismatch("1MS22CS045", ocr)
    assert same["mismatch"] is False
    assert same["detected_reg"] == "1MS22CS045"

    diff = blocks.check_roll_number_mismatch("1MS22CS099", ocr)
    assert diff["mismatch"] is True
    assert diff["submitted_reg"] == "1MS22CS099"
    assert diff["detected_reg"] == "1MS22CS045"

    # No roll number in OCR -> cannot flag mismatch
    missing = blocks.check_roll_number_mismatch("1MS22CS099", "Q1. Just an answer")
    assert missing["mismatch"] is False
    assert missing["detected_reg"] is None
