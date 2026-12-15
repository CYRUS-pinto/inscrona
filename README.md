# Inscrona

Local-first AI-powered handwritten exam evaluation and speed-grading workstation for university faculty. Upload handwritten answer sheets or multi-page booklets, run sequential local vision/LLM grading via Ollama (`glm-ocr` + `llama3.2:3b`), review per-question ink alignments with keyboard shortcuts, and export tamper-evident grade slips and CSV gradebooks.

## Prerequisites

- **Python 3.11+** (or `uv`)
- **Ollama** running locally at `http://127.0.0.1:11434`
- Two local models pulled in Ollama:
  ```bash
  ollama pull glm-ocr
  ollama pull llama3.2:3b
  ```

## Quick Start

```bash
# 1. Install dependencies (using uv or pip)
uv sync --extra dev
# OR:
pip install -r requirements.txt

# 2. Verify environment (Ollama, models, directories)
uv run python start.py --check-only

# 3. Launch the local server (binds 127.0.0.1:8000 by default; override with HOST=0.0.0.0)
uv run python start.py
```

Open **http://127.0.0.1:8000/** in your browser.

## Privacy & Local-First Defaults

- **Localhost by default**: `start.py` binds `127.0.0.1:8000`. Set `HOST` only if you intentionally expose it on a trusted LAN.
- **Local inference by default**: `/grade` and `/grade/batch` run against local Ollama (`glm-ocr` -> unload -> `llama3.2:3b` -> unload). Remote Colab T4 burst (`start_worker.py`) and optional cloud vision providers (`cloud_api.py`) are opt-in only.
- **Telemetry off by default**: Sentry is disabled unless `SENTRY_DSN` is explicitly set in `.env` (`send_default_pii=False`).

## Key Features

- **Image & multi-page booklet ingestion** — JPEG, PNG, HEIC (auto-converted via `pillow-heif`), and PDF (`pypdf`) resized to <=2000px longest edge before OCR.
- **Sequential model execution** — `glm-ocr` extracts text and unloads (`keep_alive: 0`), then `llama3.2:3b` evaluates against the rubric and unloads (fits 8 GB VRAM GPUs without OOM).
- **Speed-Grader Workstation** — Notion-styled dual-pane UI (`templates/index.html`) with keyboard shortcuts (`J`/`K` navigate, `A` approve, `E` override, `P` print slip, `Esc` close) and `pulseGlow` question-to-ink highlighting.
- **Tamper-evident audit trail** — WAL-mode SQLite ledger (`db_audit.py`), SHA-256 grade verification (`/results/{job_id}/verify-hash`), printable HTML grade slips (`/results/{job_id}/report`), and CSV/JSON audit exports.
- **Two-phase batch grading** — Enqueue multiple sheets (`/grade/batch`), cache OCR text in SQLite (`batch.py`), and re-grade against updated rubrics without re-running OCR.

## Core API Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/` | `GET` | Teacher Speed-Grader Workstation UI |
| `/health`, `/api/health`, `/api/ocr/health` | `GET` | Service, Ollama, and local OCR readiness probes |
| `/grade`, `/api/grade` | `POST` | Grade a single answer sheet (local Ollama default) |
| `/grade/batch`, `/grade/batch/{batch_id}` | `POST`/`GET` | Two-phase batch grading and status polling |
| `/api/booklet/upload` | `POST` | Upload multi-page answer booklet (images/PDF) |
| `/results`, `/results/{job_id}` | `GET` | List and inspect graded submissions |
| `/results/{job_id}/approve`, `/override` | `POST` | Teacher approval and manual score override |
| `/results/{job_id}/audit-log`, `/verify-hash` | `GET` | Audit history and SHA-256 tamper verification |
| `/results/{job_id}/report` | `GET` | Printable HTML Grade Slip |
| `/analytics/summary`, `/results/export.csv` | `GET` | Classroom summary metrics and CSV gradebook export |

## Testing & Linting

```bash
uv run pytest -q
uv run ruff check main.py
```

Tests use isolated `tmp_path` fixtures (`tests/conftest.py`) and do not modify live `database.db`, `uploads/`, or `results/`.

## Project Structure

```text
Inscrona/
├── main.py              # FastAPI app, routes, Ollama/Colab orchestration
├── batch.py             # Two-phase SQLite batch manager (batches, batch_papers)
├── db_audit.py          # WAL-mode SQLite ledger (paper_pages, grading_audit_log)
├── blocks.py            # Physical ink bounding-box segmentation & OCR dedup
├── booklet_service.py   # Multi-page booklet image/PDF ingestion & <=2000px resize
├── local_ocr.py         # Local Ollama glm-ocr adapter & health probe
├── cloud_api.py         # Optional opt-in cloud vision fallback
├── hardware.py          # Local GPU/CPU hardware detection
├── start.py             # Local launcher with pre-flight checks
├── start_worker.py      # Optional Colab T4 remote worker CLI
├── templates/
│   └── index.html       # Notion-styled Teacher Speed-Grader UI
├── tests/               # Pytest unit, integration, and security regression suite
├── docs/                # PRD, TechDesign, and market research
├── agent_docs/          # Concise brief, tech stack, and testing guide
├── uploads/             # Local uploaded images (gitignored)
└── results/             # Local graded JSON outputs (gitignored)
```
