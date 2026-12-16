# Inscrona — Pre-Flight Specification

Single source of truth for the Inscrona AI-powered handwritten answer sheet grading workstation. Mandated pre-flight artifact per `prompts/awesome/planning_prompt.md`, `implementation_prompt.md`, and `qa_prompt.md`. Every agent must read this file, `AGENTS_CONFIG.md`, and relevant `skills/*/SKILL.md` before making changes.

---

## 1. Scope & Non-Goals

### What Inscrona is
A local-first AI grading workstation for teachers. A FastAPI backend (`main.py`, ~790 lines) runs on a teacher's laptop and grades handwritten answer sheet images through a sequential pipeline:

1. **OCR** via `glm-ocr` served by local Ollama (`http://127.0.0.1:11434`), with an optional Colab remote-inference fallback (`cloud_api.py`, circuit-breaker protected).
2. **Grading** via local `llama3.2:3b` inference (configurable `LOCAL_GRADING_MODEL` env, default `llama3.2:3b`), producing per-question marks and feedback.
3. **Batch pipeline** (`batch.py`, `StagedBatchManager`) for multi-sheet jobs with phased processing (OCR phase → grading phase) and WebSocket progress broadcast.
4. **Results storage**: `results/{job_id}_grade.json` per job, CSV export, SQLite `database.db` (WAL mode) with `papers`, `pages`, `audit` tables.
5. **Mobile capture** companion (Expo/React Native, `mobile/`) that pairs via QR code, photographs answer sheets (HEIC/JPEG, resized ≤ 2000px longest edge), and streams real-time progress over WebSocket.
6. **Web playground** (`templates/index.html`) — open desktop UI for upload/grade/inspect.

### What Inscrona is NOT
- **Multi-tenant SaaS.** Single-operator workstation; no user registration, no tenant isolation, no per-user billing.
- **Cloud production auth system.** Auth is a simple pairing-token (`PAIRING_TOKENS` in memory, reset on restart); no OAuth, no passwords, no session rotation, no RBAC.
- **Payment processing.** No checkout, no subscriptions, no invoicing.
- **Production-grade sync.** `/sync/export` streams `database.db`; `/sync/import` replaces it wholesale (see §4 GAP). Not a merge/conflict-replication system.

---

## 2. Auth Model

### Current mechanism (source of truth: `main.py`)
- `PAIRING_TOKENS: Dict[str, dict] = {}` — in-memory map `token -> {url, expires, created}`; reset on restart.
- `security = HTTPBearer(auto_error=False)`
- `verify_token(credentials = Depends(security)) -> str` — returns the bearer token if present in `PAIRING_TOKENS`; otherwise raises 401.
- `ws_auth(websocket, token) -> str` — WebSocket equivalent; rejects tokens not in `PAIRING_TOKENS`.

### Current coverage (GAP)
- **Web routes open:** `/`, `/health`, `/grade`, `/grade/batch`, `/results`, `/results/export.csv`, `/results/{job_id}`, `/results/{job_id}/image`, `/hardware`, `/sentry-debug` — no auth dependency (per `ARCHITECTURE.md`: "web playground: open, no auth").
- **Mobile token-gated:** `/api/pair`, `/api/health`, `/api/grade`, `/ws/progress` require `Depends(verify_token)` (per `mobile/src/api/client.ts` and `main.py`).
- `PAIRING_TOKENs` populated via `/api/pair` (mobile pairing flow, QR/scan in mobile app).

### Target state
- Unified `Depends(security)` / `verify_token` on **all** state-changing and data routes (POST/PUT/DELETE and all GET data routes), web and mobile alike.
- Pairing flow remains: mobile app scans QR from laptop terminal → obtains `base_url` + `pairing_token` → stores in `authStore` (Zustand + `expo-secure-store`) → sends `Authorization: Bearer <token>` on every API/WebSocket request.
- Web routes may remain open for the read-only playground `/` and `/health` only; this is an explicit, documented exception, not the default.

---

## 3. API Contract

### Shared-contract principle
Web (`templates/index.html` + `main.py`) and mobile (`mobile/src/api/client.ts`) call the **same** FastAPI routes. A shared schema (OpenAPI emitted by FastAPI, or a committed `openapi.yaml`) must exist to prevent web/mobile drift. Every route must document: method, auth requirement, request shape, response shape.

### Current endpoints (factual, from `main.py`, `sync.py`)

| Route | Method | Auth | Request | Response |
| :--- | :--- | :--- | :--- | :--- |
| `/` | GET | none (open) | — | `FileResponse` (`templates/index.html`) |
| `/health` | GET | none (open) | — | `{status, ...}` |
| `/hardware` | GET | none (open) | — | hardware info |
| `/grade` | POST | open (web); `/api/grade` gated | `GradeRequest` (image + rubric) | `GradeResult` |
| `/grade/batch` | POST | open | batch file list + rubric | batch id + status |
| `/grade/batch/{batch_id}` | GET | open | path `batch_id` | batch status |
| `/grade/batch/{batch_id}/regrade` | POST | open | path `batch_id` | regrade result |
| `/results` | GET | open | — | `{results: [...]}` |
| `/results/export.csv` | GET | open | — | CSV stream |
| `/results/{job_id}/image` | GET | open | path `job_id` | image file / 404 |
| `/results/{job_id}` | GET | open | path `job_id` | full grading JSON |
| `/sync/export` | GET | open | — | `database.db` file stream (`application/x-sqlite3`) |
| `/sync/import` | POST | open | `UploadFile` (sqlite file) | replaces `database.db` |
| `/ws/progress` | WS | token-gated (`ws_auth`) | query `token` | progress frames |
| `/api/pair` | GET | token-gated | `PairRequest {base_url}` | `{token, url, qr_data, expires}` |
| `/api/health` | GET | token-gated | — | `{status}` |
| `/api/grade` | POST | token-gated | `GradeRequest` | `GradeResult` + WS progress |
| `/sentry-debug` | GET | none | — | triggers `1/0` (test only) |

### Required contract additions
- Every new/changed route records method, auth requirement, request/response shape in the shared schema before implementation.
- Mobile `/api/*` endpoints must keep parity with web equivalents; client.ts method signatures mirror route shapes.

---

## 4. Data Schema

### SQLite `database.db` (WAL mode)
Used by `batch.py` (`StagedBatchManager(db_path="database.db")`). Tables:
- `papers` — one row per graded answer-sheet job.
- `pages` — pages belonging to a paper.
- `audit` — audit trail of pipeline events.

Exact DDL is not reproduced here; the authoritative schema lives in `batch.py`/`database.db` migrations. Agents must read `batch.py` before touching schema.

### `results/{id}_grade.json` shape
Per-job grading result JSON (from `GradeResult` Pydantic model in `main.py`):
- `GradeResult`: total marks, per-question `QuestionGrade[]` (question id, awarded marks, max marks, feedback, optional flag), letter grade, confidence, OCR transcript.
- `QuestionGrade`: `question_id`, `marks_awarded`, `max_marks`, `feedback`, `is_optional`.
- `GradeRequest`: image source, rubric text, `return_question_breakdown` flag.

### Sync semantics
- `/sync/export` (GET): streams `database.db` as `application/x-sqlite3`, filename `database.db`. 404 if missing.
- `/sync/import` (POST): accepts `UploadFile`, **replaces** `database.db` wholesale (`shutil.copyfileobj` over the existing file). **GAP:** import is destructive/non-merge; no validation of the incoming database, no backup of the existing file, no non-destructive option. Target: non-destructive import with conflict resolution.

---

## 5. Agent Pre-Flight Contract

Mandatory before any agent reads, writes, or changes code in this repo:

1. **Read these three artifacts first:** `AGENTS_CONFIG.md`, `SPEC.md` (this file), and the relevant `skills/*/SKILL.md` for the change being made.
2. **Clarity Gate:** If a requirement is ambiguous (route shape, auth coverage, sync behavior, table semantics), the agent **must pause** and pose **3 clarifying questions** to the user before writing code. Do not infer intent.
3. **Outside Judge:** Before marking work Done, an independent test (not the implementation itself) must reproduce the behavior/fix and confirm it. Verification is metric-driven (before/after health score), not "it runs."

These three rules are non-negotiable and apply to Planner, Implementer, and QA roles equally (`AGENTS_ORCHESTRATION.md` Planner → Implementer → QA lifecycle).

---

### Sections
1. Scope & Non-Goals
2. Auth Model
3. API Contract
4. Data Schema
5. Agent Pre-Flight Contract