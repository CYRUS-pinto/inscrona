# Inscrona

Local-first AI-powered handwritten exam evaluation and speed-grading workstation for university faculty. Upload handwritten answer sheets or multi-page booklets from laptop or phone, run sequential local vision/LLM grading via Ollama (`glm-ocr` + `llama3.2:3b`), enforce deterministic choice rules, and export HMAC-SHA256 tamper-evident grade slips and CSV gradebooks.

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

# 3. Launch the local server (binds 127.0.0.1:8000 by default)
uv run python start.py
```

Open **http://127.0.0.1:8000/** in your browser (or install as a Mobile PWA on your phone over trusted LAN).

## Privacy, Security & Local-First Defaults

- **Localhost by default**: `start.py` binds `127.0.0.1:8000`. If `HOST` is set to a non-loopback address (e.g. `0.0.0.0`), `start.py` automatically enforces an ephemeral `INSCRONA_API_TOKEN` bearer token on all protected endpoints.
- **Local inference by default**: `/grade`, `/grade/batch`, and `/api/booklet/{job_id}/grade` run sequentially against local Ollama (`glm-ocr` -> unload -> `llama3.2:3b` -> unload). Colab T4 burst (`start_worker.py`) and optional cloud vision (`cloud_api.py`) are opt-in only.
- **HMAC-SHA256 chained audit trail**: Grade slips and override audit logs are HMAC-signed (`INSCRONA_HMAC_SECRET`) and hash-chained (`prev_hash`), verifiable via `/results/{job_id}/audit-log/verify-chain`.
- **Zero telemetry by default**: Sentry is disabled unless `SENTRY_DSN` is explicitly set (`send_default_pii=False`); the offline/live accuracy harness (`scripts/eval_accuracy.py`) hard-disables Sentry.
- **CSV formula-injection protection**: All CSV exports neutralize leading `=`, `+`, `-`, `@`, `\t`, `\r` cells.

## Key Features

- **Pre-OCR quality & anti-loop pipeline** — Automatic HEIC/RGBA->RGB normalization (`<=1024px`), pure-Pillow blur/darkness quality gate (`image_quality_warning`), generic OCR loop deduplication, and pre-grading OCR quality gate.
- **Multi-page booklet intelligence** — PDF/image ingestion (`booklet_service.py`), automatic out-of-order page reordering from written page numbers (`order_pages_by_ocr`), and OCR roll-number mismatch flagging (`roll_number_mismatch`).
- **Deterministic choice rules** — Handles both over-attempts (`M > N`, keeping best `N`) and under-attempts (`M < N`, zeroing missing required questions so `max_total_marks` is never inflated).
- **Reusable Exam Templates & Set A/B/C versions** — SQLite WAL CRUD (`templates_service.py`), header-based Set A/B/C auto-matching (`/api/templates/match-set`), and pre-grading rubric sanity checks (`/api/rubric/sanity-check`).
- **Mid-grading single-question regrade** — Update one question's rubric (`/api/results/regrade-question`) across cached OCR transcripts, recompute totals/HMAC hashes, log to audit trail, and return per-student mark diffs.
- **Teacher Speed-Grader Workstation & Mobile PWA** — Notion-styled dual-pane UI (`templates/index.html`, `static/manifest.json`, `static/sw.js`) with keyboard shortcuts (`J`/`K`, `A`, `E`, `P`, `Esc`), mobile rear-camera capture, `localStorage` draft recovery, one-tap WhatsApp/clipboard share, subject-level analytics, and filtered bulk CSV export.

## Core API Endpoints

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/` | `GET` | Teacher Speed-Grader Workstation UI (PWA) |
| `/health`, `/api/health`, `/api/ocr/health` | `GET` | Service, Ollama, and local OCR readiness probes |
| `/grade`, `/api/grade` | `POST` | Grade a single answer sheet (local Ollama default) |
| `/grade/batch`, `/grade/batch/{batch_id}` | `POST`/`GET` | Two-phase batch grading and status polling |
| `/api/booklet/upload`, `/api/booklet/{job_id}/grade` | `POST` | Multi-page booklet ingestion, auto-ordering, and holistic grading |
| `/api/templates`, `/api/templates/{id}` | `GET`/`POST`/`DELETE` | Reusable exam templates CRUD (supports `?subject=` and `?set_label=`) |
| `/api/templates/match-set` | `POST` | Detect Set A/B/C from OCR header and match template |
| `/api/rubric/sanity-check` | `POST` | Pre-grading rubric/answer-key completeness check |
| `/api/results/regrade-question` | `POST` | Re-grade a single question across papers and return mark diffs |
| `/results`, `/results/{job_id}` | `GET` | List and inspect graded submissions |
| `/results/{job_id}/approve`, `/override` | `POST` | Teacher approval and manual score override |
| `/results/{job_id}/audit-log`, `/verify-hash`, `/audit-log/verify-chain` | `GET` | Audit history, grade slip HMAC check, and hash-chain verification |
| `/results/{job_id}/report` | `GET` | Printable HTML Grade Slip |
| `/analytics/summary`, `/analytics/subjects` | `GET` | Classroom summary metrics and cross-exam subject analytics |
| `/results/export.csv`, `/export/csv/bulk` | `GET` | Gradebook CSV export and filtered department/semester bulk CSV export |

## Testing & Accuracy Evaluation

```bash
# Run the full 119-test isolated suite (never touches live database.db, uploads/, or results/)
uv run pytest -q

# Lint
uv run ruff check main.py

# Local Lane A accuracy benchmark (offline audit or live local Ollama eval)
uv run python scripts/eval_accuracy.py --results-dir results
uv run python scripts/eval_accuracy.py --live-dir <local_papers_dir> --limit 5 --strict
```

Verified live on local RX 6600M (8 GB VRAM) across real handwritten HEIC exam scripts: **0.0% OCR loop rate**, **0 math mismatches**, **42.3s p50 end-to-end latency**, **0 telemetry events**.

## Project Structure

```text
Inscrona/
├── main.py              # FastAPI backend, routes, Ollama/Colab orchestration, choice rules
├── batch.py             # Two-phase SQLite batch manager (batches, batch_papers)
├── db_audit.py          # WAL-mode SQLite ledger, HMAC-SHA256 chained audit trail
├── templates_service.py # SQLite WAL Exam Templates CRUD & Set A/B/C filtering
├── blocks.py            # Ink segmentation, OCR loop dedup, quality gate, page ordering, set/roll detection
├── booklet_service.py   # Multi-page booklet image/PDF ingestion & normalization
├── local_ocr.py         # Local Ollama glm-ocr adapter & health probe
├── cloud_api.py         # Optional opt-in cloud vision fallback (disabled by default)
├── hardware.py          # Local GPU/CPU (CUDA, AMD Vulkan, CPU) detection
├── start.py             # Local launcher with pre-flight checks & non-loopback auth guard
├── start_worker.py      # Optional Colab T4 remote worker CLI
├── templates/
│   └── index.html       # Notion-styled Teacher Speed-Grader Workstation UI
├── static/              # Installable Teacher Mobile PWA (manifest.json, sw.js, icon.svg)
├── scripts/
│   └── eval_accuracy.py # Lane A local OCR & grading accuracy harness
├── tests/               # 119-test isolated pytest suite (unit, integration, security, stress)
├── docs/                # PRD, TechDesign, and market research
├── agent_docs/          # Concise brief, tech stack, and testing guide
├── uploads/             # Local uploaded images (gitignored)
└── results/             # Local graded JSON outputs (gitignored)
```
