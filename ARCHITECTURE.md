# Inscrona Architecture

Inscrona is a cross-platform ecosystem designed for seamless productivity across desktop and mobile environments.

## 1. System Overview

```text
┌─────────────────────────────────────────────────────────────┐
│              Clients (no shared contract)                    │
├──────────────────┬──────────────────┬───────────────────────┤
│  Web playground  │   Mobile (Expo)  │   curl / tests        │
│ `templates/`     │   `mobile/`      │   `test_pipeline.py`  │
│ `index.html`     │   `src/api/`     │   `bench_5.ps1`       │
│  open, no auth   │   token-gated*   │   open, no auth       │
└────────┬─────────┴────────┬─────────┴──────────┬────────────┘
         │                  │                     │
         ▼                  ▼                     ▼
┌─────────────────────────────────────────────────────────────┐
│              FastAPI (`main.py`, 790 lines)                  │
│  web routes │ mobile `/api/*` │ WS `/ws/progress`           │
│  Sync endpoints (`sync.py`)                                 │
└─────────────────────────────────────────────────────────────┘
         │
         ▼
┌─────────────────────────────────────────────────────────────┐
│   Inference: local Ollama → Colab fallback                  │
│   `local_ocr.py`, `blocks.py`, `cloud_api.py`, `batch.py`   │
│   `glm-ocr` OCR → `llama3.2:3b` grade → `results/*.json`     │
└─────────────────────────────────────────────────────────────┘
```

## 2. Core Components

### A. Workstation (Server)
- **Framework:** FastAPI (`main.py`)
- **Database:** SQLite (`database.db`) in WAL mode.
- **Sync Endpoints:** `/sync/export` (GET) and `/sync/import` (POST) in `sync.py`.
- **Pipeline:** `local_ocr.py`, `blocks.py` (OCR/block extraction), `cloud_api.py` (remote inference), `batch.py` (staged batch processing).
- **Storage:** `uploads/` for raw images, `results/` for processed JSON outcomes.

### B. Mobile Companion
- **Framework:** React Native/Expo (`mobile/`)
- **Connectivity:** WebSocket progress tracking, token-gated API endpoints for pairing and grading.
- **State:** Local persistence for offline-first behavior (queued uploads).

### C. Web UI
- **Interface:** `templates/index.html` (Serves the playground playground for desktop workflows).

## 3. Data Strategy
- **Local-First:** Workstation manages the SQLite database and raw file storage.
- **Sync via API:** Mobile clients pair and synchronize state via API endpoints, ensuring eventual consistency.
- **Persistence:** SQLite WAL mode ensures safe, concurrent read/write operations during batch processing.
