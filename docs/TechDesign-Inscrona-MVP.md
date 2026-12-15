# Technical Design Document: Inscrona MVP

```json
{
  "schemaVersion": 1,
  "documentType": "techdesign",
  "appName": "Inscrona",
  "stack": {
    "frontend": "HTML5, Vanilla CSS3 (Notion Design Tokens), Modern JS (ES2024)",
    "backend": "FastAPI (Python 3.11+), Uvicorn",
    "database": "SQLite (database.db, WAL mode for audit/pages) + Local JSON grade artifacts (results/)",
    "ml_engine": "Local Ollama (glm-ocr + llama3.2:3b sequential) + optional opt-in Colab Tesla T4 GPU burst"
  },
  "commands": {
    "dev": "uv run uvicorn main:app --host 127.0.0.1 --port 8000",
    "test": "uv run pytest -q"
  },
  "deployment": "Localhost Workstation (127.0.0.1:8000; HOST env override) + optional Pinggy/Cloudflare tunnel",
  "verification": "Pytest suite (isolated tmp_path fixtures) + Ruff + Chrome DevTools MCP"
}
```

## System Architecture

Inscrona operates as a local-first FastAPI grading server coupled with a sequential Ollama OCR/grading pipeline (`glm-ocr` -> unload -> `llama3.2:3b` -> unload) so consumer 8 GB VRAM GPUs never OOM. Evaluators use a single-page Notion-styled workstation (`templates/index.html`) with keyboard-driven speed grading, ink-block synchronization, and SHA-256 audit verification.

```mermaid
flowchart TD
    A[Student Handwritten Sheet / Booklet] --> B[FastAPI Ingestion: /grade, /grade/batch, /api/booklet/upload]
    B --> C[Pillow / pillow-heif / pypdf Normalizer <=2000px + blocks.py Ink Segmentation]
    C --> D{Inference Routing - Local First}
    D -->|Default Local| E[Ollama glm-ocr -> unload -> llama3.2:3b -> unload]
    D -->|Explicit Opt-In Burst| F[Colab T4 GPU Worker - start_worker.py]
    E --> G[Rubric & Choice Rule Evaluation]
    F --> G
    G --> H[(Local JSON results/ + SQLite database.db)]
    H --> I[Teacher Speed-Grader Workstation - templates/index.html]
    I --> J[Classroom Summary Ribbon - /analytics/summary]
    I --> K[Printable Grade Slip & SHA-256 Audit - /report, /verify-hash]
```

## Data Schema & Storage

Inscrona currently uses a hybrid local store: SQLite (`database.db`) for batch orchestration, multi-page booklet registration, and tamper-evident audit logs, paired with flat JSON files (`results/{job_id}_grade.json`) and normalized JPEG images (`uploads/`) for individual graded submissions.

### SQLite Tables (Implemented)

#### `batches` (`batch.py`)
- `batch_id`: TEXT PRIMARY KEY
- `rubric`: TEXT
- `engine`: TEXT (`local`, `colab_burst`, `cloud_flash`)
- `status`: TEXT (`pending`, `phase1_ocr`, `phase2_grading`, `completed`, `failed`)
- `current_phase`: INTEGER
- `total_papers`: INTEGER
- `created_at`: REAL

#### `batch_papers` (`batch.py`)
- `job_id`: TEXT PRIMARY KEY
- `batch_id`: TEXT REFERENCES `batches(batch_id)`
- `filename`: TEXT
- `file_path`: TEXT
- `ocr_text`: TEXT
- `marks`: REAL
- `max_marks`: REAL
- `percentage`: REAL
- `confidence`: REAL
- `confidence_level`: TEXT
- `feedback`: TEXT
- `status`: TEXT (`pending`, `ocr_done`, `graded`, `failed`)
- `error_message`: TEXT
- `created_at`: REAL

#### `paper_pages` (`db_audit.py`, WAL mode)
- `id`: INTEGER PRIMARY KEY AUTOINCREMENT
- `job_id`: TEXT NOT NULL
- `page_num`: INTEGER NOT NULL
- `image_path`: TEXT NOT NULL
- `thumbnail_path`: TEXT
- `width`: INTEGER
- `height`: INTEGER
- `created_at`: TIMESTAMP DEFAULT CURRENT_TIMESTAMP
- `UNIQUE(job_id, page_num)`

#### `grading_audit_log` (`db_audit.py`, WAL mode)
- `id`: INTEGER PRIMARY KEY AUTOINCREMENT
- `job_id`: TEXT NOT NULL
- `student_reg`: TEXT
- `question_id`: TEXT
- `old_score`: REAL
- `new_score`: REAL
- `evaluator_name`: TEXT DEFAULT `'Faculty Evaluator'`
- `reason`: TEXT
- `timestamp`: REAL NOT NULL
- `sha256_hash`: TEXT NOT NULL

### Local Filesystem Artifacts
- `uploads/{job_id}.jpg` / `uploads/{job_id}_p{page_num}.jpg`: Normalized JPEG images (<=2000px longest edge).
- `results/{job_id}_grade.json`: Structured grade payload (`job_id`, `student_name`, `reg_no`, `marks`, `max_marks`, `confidence`, `feedback`, `ocr_text`, `per_question_grades`, `blocks`, `sha256_verification_hash`, `status`).

## API Endpoints (Implemented in `main.py`)

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Main Teacher Speed-Grader Workstation UI (`templates/index.html`) |
| `GET` | `/health` | Service health check and Colab circuit breaker status |
| `GET` | `/hardware` | Local GPU/CPU hardware profile and recommended inference settings |
| `GET` | `/results` | List previously graded submissions from `results/` |
| `GET` | `/results/export.csv` | Export classroom gradebook as CSV (with formula neutralization) |
| `GET` | `/analytics/summary` | Aggregate stats: total graded, average %, pass rate, needs-review count |
| `GET` | `/results/{job_id}` | Full JSON details of a graded paper, rubric items, and ink blocks |
| `GET` | `/results/{job_id}/image` | Serve uploaded answer sheet image |
| `POST` | `/results/{job_id}/approve` | Mark paper verified by teacher and append audit log entry |
| `POST` | `/results/{job_id}/override` | Submit manual teacher score/feedback overrides and append audit log |
| `GET` | `/results/{job_id}/pages` | List registered booklet pages for a job |
| `GET` | `/results/{job_id}/pages/{page_num}/image` | Serve a specific booklet page image |
| `GET` | `/results/{job_id}/audit-log` | Retrieve chronological grading audit log entries |
| `GET` | `/results/{job_id}/verify-hash` | Recompute SHA-256 digest and compare against stored/audited hash |
| `GET` | `/results/{job_id}/audit-log/export` | Export audit trail as CSV or JSON (`?format=csv|json`) |
| `GET` | `/results/{job_id}/report` | Printable HTML Grade Slip with escaped fields and hash verification |
| `POST` | `/grade` | Grade a single answer sheet (local Ollama default; optional burst opt-in) |
| `POST` | `/grade/batch` | Enqueue a multi-paper two-phase batch grading job |
| `GET` | `/grade/batch/{batch_id}` | Poll batch progress and per-paper status |
| `POST` | `/grade/batch/{batch_id}/regrade` | Re-run Phase 2 grading over cached OCR text with a new rubric |
| `GET` | `/api/health` | Ollama model readiness probe (`glm-ocr`, `llama3.2:3b`) |
| `GET` | `/api/ocr/health` | Local OCR daemon health & installed vision models (`local_ocr.py`) |
| `POST` | `/api/ocr/extract` | Standalone local GLM-OCR extraction for a single image |
| `POST` | `/api/booklet/upload` | Multi-page answer booklet upload (images/PDF) -> `paper_pages` |
| `POST` | `/api/grade` | Programmatic JSON grading endpoint |

## UI & Design System

Adheres strictly to `notion.design.md` specifications:
- **Palette**: `#0a1530` navy dark header, `#5645d4` deep purple action accent, `#f6f5f4` canvas surface, `#e5e3df` structural dividers.
- **Typography**: Inter, -apple-system, BlinkMacSystemFont with tabular numerals (`JetBrains Mono` for scores/IDs).
- **Geometry**: 8px rounded corners for buttons/inputs, 12px for cards/containers, 9999px for status pills.
- **Interactions**: Keyboard navigation (`J`/`K`/`A`/`E`/`P`/`Esc`), smooth scroll + `pulseGlow` ink highlighting on rubric item click.

## Security & Privacy

- **Local-First Boundary**: Server binds `127.0.0.1:8000` by default (`HOST` env override). Student scripts remain local unless the operator explicitly opts into Colab T4 burst or cloud vision APIs.
- **Telemetry Off by Default**: Sentry is disabled unless `SENTRY_DSN` is explicitly provided via environment variable (`send_default_pii=False`).
- **Input & Output Hardening**: Strict `job_id` validation + path containment checks, HTML escaping on printable reports, and CSV formula-prefix neutralization on exports.
- **Auth (Pending Owner Decision)**: Localhost-only in MVP; network exposure requires adding an authentication layer before LAN/internet deployment.

## Roadmap (Not Yet Implemented)

The following items from research/PRD are intentionally deferred beyond the current MVP:
- **PaddleOCR / PP-DocLayout**: Deep layout segmentation for complex tables, diagrams, and nested sub-parts.
- **BGE-M3 + BGE-Reranker-v2-M3**: Hybrid semantic-similarity ensemble scoring alongside LLM rubric grading.
- **Student Review Portal**: Dedicated read-only student login view for disputing/inspecting graded sheets.
- **Normalized SQLite `jobs` & `per_question_grades` Tables**: Migrating individual `results/*_grade.json` files into relational SQLite tables.

## Handoff Context

- **App Name:** Inscrona
- **Technical Level:** Developer
- **Platform:** Web Application (FastAPI + Vanilla HTML5/CSS3/JS + SQLite + Ollama)
- **Budget:** $0 local execution (Ollama + optional free Colab T4 GPU burst)
- **Timeline:** Active MVP hardening
- **Mode:** Guided Vibe-Coding Workflow
- **Constraints:** Sequential model loading (<=8 GB VRAM), <=2000px image cap for GLM-OCR, local-first student data privacy
- **Decisions:** Single-page dual-pane speed grader, WAL-mode audit ledger, opt-in-only cloud/telemetry
- **Open Questions:** Authentication model for non-localhost/college LAN deployment
