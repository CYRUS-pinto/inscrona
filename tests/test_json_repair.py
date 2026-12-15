"""tests/test_json_repair.py — Tests the REAL JSON repair function imported from main.py."""

import main


def _get_repair_fn():
    """Fetch production repair_json_string from main (must exist and import re)."""
    assert hasattr(main, "repair_json_string"), (
        "main.py must export repair_json_string(cleaned: str) -> dict"
    )
    return main.repair_json_string


def test_missing_comma_strings():
    repair = _get_repair_fn()
    raw = '''{
        "feedback": "Well done."
        "confidence_level": "high"
    }'''
    res = repair(raw)
    assert res["feedback"] == "Well done."
    assert res["confidence_level"] == "high"


def test_missing_comma_numbers_and_booleans():
    repair = _get_repair_fn()
    raw = '''{
        "total_marks": 18.5
        "passed": true
        "percentage": 92.5
    }'''
    res = repair(raw)
    assert res["total_marks"] == 18.5
    assert res["passed"] is True
    assert res["percentage"] == 92.5


def test_missing_comma_in_list_of_objects():
    repair = _get_repair_fn()
    raw = '''{
        "questions": [
            {"num": 1, "marks": 5}
            {"num": 2, "marks": 5}
        ]
    }'''
    res = repair(raw)
    assert len(res["questions"]) == 2
    assert res["questions"][1]["marks"] == 5


def test_trailing_commas():
    repair = _get_repair_fn()
    raw = '''{
        "total_marks": 20,
        "questions": [1, 2, ],
    }'''
    res = repair(raw)
    assert res["total_marks"] == 20
    assert res["questions"] == [1, 2]


def test_unclosed_truncation():
    repair = _get_repair_fn()
    raw = '''{
        "total_marks": 20,
        "items": [
            {"id": 1}'''
    res = repair(raw)
    assert res["total_marks"] == 20
    assert res["items"][0]["id"] == 1
