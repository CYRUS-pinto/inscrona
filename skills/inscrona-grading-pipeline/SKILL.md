---
name: inscrona-grading-pipeline
description: Trigger this when grading, OCR, or batch processing is required.
---
# Grading Pipeline Skill
- **Primary Tool:** `batch.py`
- **Verification:** Run tests via `PYTHONPATH=. .venv/Scripts/python -m pytest tests/test_batch_engine.py`
- **Data:** SQLite (WAL mode) accessed by `database.db`.
- **Workflow:** 
  1. Queue job in `templates/index.html`.
  2. Run `python batch.py`.
  3. Verify via `tests/`.
