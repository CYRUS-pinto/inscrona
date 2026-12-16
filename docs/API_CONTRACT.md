# Inscrona API Contract

Shared web/mobile API contract for the Inscrona AI-powered handwritten answer sheet grading workstation. This document is the single source of truth for every client (web playground, mobile Expo app, curl/tests) that talks to the FastAPI backend (`main.py` + `sync.py`).

**Status:** target-state contract. It documents the routes as they exist today and the intended auth target state described in `SPEC.md` §2/§3. Where current behavior differs from the target, both are noted.

---

## 1. Shared Contract Principle

All clients — the web playground (`templates/index.html` served by `main.py`), the mobile companion (`mobile/src/api/client.ts`), and any `curl`/test caller — must use the same endpoints, the same auth model, and the same request/response shapes. Web/mobile drift is prevented by this document being the single source of truth: any endpoint addition, removal, or shape change must be reflected here before it is implemented, and `mobile/src/api/client.ts` must keep parity with the web routes in `main.py`. OpenAPI emitted by FastAPI is the machine-readable rendering of this contract; this document is the human-readable authority.

---

## 2. Authentication Model

### Pairing-token based
Auth is a simple, single-operator pairing token (not OAuth, not passwords, no RBAC):

- `PAIRING_TOKENS: Dict[str, dict]` — in-memory map `token -> {url, expires, created}`; reset on server restart.
- `security = HTTPBearer(auto_error=False)` — FastAPI bearer security, non-auto-erroring so routes can opt in.
- `verify_token(credentials) -> str` — returns the bearer token if present in `PAIRING_TOKENS` and not expired; otherwise raises `HTTPException(401, "Invalid authentication" / "Invalid or expired token" / "Token expired")` and deletes expired tokens.
- `ws_auth(websocket, token) -> str` — WebSocket equivalent; rejects unknown/expired tokens with close code `4001` and HTTP 401.

### Mobile
Token stored in `expo-secure-store` (key `inscrona_pairing_token`) by `ApiClient.setBackend` / `authStore.pair`. Sent as `Authorization: Bearer <token>` on every state-changing request and passed as a query param on `/ws/progress`. Mobile pairing flow: mobile app scans QR from laptop terminal → obtains `base_url` + `pairing_token` → stores both in `authStore` (Zustand + `expo-secure-store`) → sends `Authorization: Bearer <token>` on every API/WebSocket request.

### Web (target state)
Web routes are currently open (GAP per `SPEC.md` §2 and `ARCHITECTURE.md`). Target state: `Depends(verify_token)` on all data/state routes, web and mobile alike. Read-only playground `/` and `/health` remain the documented open exception.

### Open routes (current + target)
| Route | Auth |
| --- | --- |
| `GET /` | none (open) |
| `GET /health` | none (open) |
| `GET /hardware` | none (open) |
| `GET /sentry-debug` | none (open, test only) |

### Gated routes (target state; mobile gated today)
| Route | Auth |
| --- | --- |
| `GET /results` | `Depends(verify_token)` |
| `GET /results/export.csv` | `Depends(verify_token)` |
| `GET /results/{job_id}/image` | `Depends(verify_token)` |
| `GET /results/{job_id}` | `Depends(verify_token)` |
| `POST /grade` | `Depends(verify_token)` |
| `POST /grade/batch` | `Depends(verify_token)` |
| `GET /grade/batch/{batch_id}` | `Depends(verify_token)` |
| `POST /grade/batch/{batch_id}/regrade` | `Depends(verify_token)` |
| `GET /sync/export` | `Depends(verify_token)` |
| `POST /sync/import` | `Depends(verify_token)` |
| `WS /ws/progress` | `ws_auth` (query `token`) |

Mobile-only aliases (token-gated today): `GET /api/pair`, `GET /api/health`, `POST /api/grade`. These mirror their web equivalents and require `Depends(verify_token)`.

---

## 3. Endpoint Contract Table

| Method | Path | Auth | Request shape | Response shape | Status codes |
| --- | --- | --- | --- | --- | --- |
| GET | `/` | open | — | `FileResponse` (`templates/index.html`, `text/html`) | 200 |
| GET | `/health` | open | — | `{status, mode, colab_circuit_open, cloud_api_available, hardware}` | 200 |
| GET | `/hardware` | open | — | `{hardware, recommended}` | 200 |
| GET | `/sentry-debug` | open | — | triggers `1 / 0` (test only, never returns) | 500 |
| GET | `/results` | gated (target) | — | `{results: [{job_id, reg_no, student_name, marks, confidence, total_marks, max_total_marks, percentage, overall_confidence, feedback, timestamp}]}` | 200 |
| GET | `/results/export.csv` | gated (target) | — | CSV stream, `text/csv`, `Content-Disposition: attachment; filename=grades_export.csv` | 200 |
| GET | `/results/{job_id}/image` | gated (target) | path `job_id` | image file (`.jpg/.jpeg/.png/.webp`) or 404 | 200, 404 |
| GET | `/results/{job_id}` | gated (target) | path `job_id` | full grading JSON (`GradeResult`-shaped, augmented with `timestamp`, `reg_no`, `student_name`, `blocks`, `choice_options`) | 200, 404 |
| POST | `/grade` | gated (target); web open today | `multipart/form-data`: `file` (image), `rubric` (str), `question_paper_file` (optional), `question_paper` (optional str), `structured_rubric` (optional JSON str), `return_ocr` (bool), `return_question_breakdown` (bool), `burst` (bool), `warm` (bool) | `GradeResult` | 200, 400 (empty file / unsupported format), 500 (inference or validation failure) |
| POST | `/grade/batch` | gated (target); web open today | `multipart/form-data`: `files[]` (images), `rubric` (str), `engine` (str, default `"auto"`) | `{batch_id, total_papers, engine, status: "queued", message}` | 202, 400 (no files / no valid images) |
| GET | `/grade/batch/{batch_id}` | gated (target); web open today | path `batch_id` | batch status from `StagedBatchManager.get_status` | 200, 404 (unknown batch) |
| POST | `/grade/batch/{batch_id}/regrade` | gated (target); web open today | path `batch_id` + form `rubric` (str) | `{batch_id, status: "phase2_grading", message}` | 202, 404 |
| GET | `/sync/export` | gated (target); open today | — | `database.db` file stream, `application/x-sqlite3`, filename `database.db` | 200, 404 (database missing) |
| POST | `/sync/import` | gated (target); open today | `UploadFile` (sqlite file) | `{message, filename, status: "success"}` | 200, 500 (import failure) |
| WS | `/ws/progress` | gated (`ws_auth`, query `token`) | query `token` | progress frames `{stage, progress, message, result?}` broadcast per `job_id` via `ACTIVE_WS` | 101, 4001 close (invalid/expired token) |

Mobile alias endpoints (token-gated):

| Method | Path | Auth | Request shape | Response shape |
| --- | --- | --- | --- | --- |
| GET | `/api/pair` | gated | `PairRequest {base_url}` (query) | `{token, url, expires_at, qr_data}` |
| GET | `/api/health` | gated | — | `{status, models: {ocr, grading}, version}` or `{status: "degraded", error}` |
| POST | `/api/grade` | gated | same multipart as `POST /grade` | `GradeResult` + WS progress |

---

## 4. Request/Response Schemas

### Grade request (`POST /grade`, `POST /api/grade`)
`multipart/form-data`:

| Field | Type | Required | Default | Notes |
| --- | --- | --- | --- | --- |
| `file` | file (image) | yes | — | `.jpg/.jpeg/.png/.heic/.heif/.webp`; HEIC converted to JPEG; resized if longest edge > 1024 |
| `rubric` | str | no | `"Rate the answer on a scale of 0-10..."` | free-text grading instruction |
| `question_paper_file` | file | no | — | optional question paper image |
| `question_paper` | str | no | `""` | optional question paper text |
| `structured_rubric` | str (JSON) | no | `null` | JSON-encoded `GradingRubric` |
| `return_ocr` | bool | no | `true` | include OCR text in response |
| `return_question_breakdown` | bool | no | `true` | include per-question grades |
| `burst` | bool | no | `true` | enable Colab burst fallback |
| `warm` | bool | no | `false` | warm inference flag |

### Batch request (`POST /grade/batch`)
`multipart/form-data`:

| Field | Type | Required | Default | Notes |
| --- | --- | --- | --- | --- |
| `files[]` | file[] (images) | yes | — | one or more answer-sheet images |
| `rubric` | str | no | `"Rate the answer on a scale of 0-10..."` | shared rubric for all papers |
| `engine` | str | no | `"auto"` | `"auto"`, `"cloud_flash"`, `"colab_burst"`, or staged local |

### Batch response (`POST /grade/batch`, 202)
```json
{
  "batch_id": "<uuid4 hex 12 chars>",
  "total_papers": <int>,
  "engine": "<str>",
  "status": "queued",
  "message": "Batch accepted and processing in background"
}
```

### Batch status (`GET /grade/batch/{batch_id}`)
Returned by `StagedBatchManager.get_status(batch_id)` — shape includes batch phase, papers, and per-paper OCR/grade state (authoritative DDL/runtime shape in `batch.py`).

### Regrade response (`POST /grade/batch/{batch_id}/regrade`, 202)
```json
{
  "batch_id": "<str>",
  "status": "phase2_grading",
  "message": "Re-grading started using cached OCR transcripts"
}
```

### Result object (`GradeResult`)
Returned by `GET /results/{job_id}`, `POST /grade`, `POST /api/grade`, and items in `GET /results`:

| Field | Type | Notes |
| --- | --- | --- |
| `job_id` | str | uuid4 hex |
| `total_marks` | float | ≥ 0 |
| `max_total_marks` | float | > 0 |
| `percentage` | float | 0–100 |
| `overall_confidence` | float | 0–1 |
| `confidence_level` | str | `"high"` \| `"medium"` \| `"low"` |
| `feedback` | str | ≤ 2000 chars |
| `question_grades` | `QuestionGrade[]` | per-question breakdown |
| `ocr_text` | str | ≤ 50000 chars (may be omitted if `return_ocr=false`) |
| `blocks` | `list[dict]` | physical ink document blocks |
| `processing_time_ms` | int | ≥ 0 |
| `model_used` | str | ≤ 50 chars |
| `fallback_used` | bool | Colab fallback used |
| `flags` | `str[]` | e.g. `low_confidence`, `minimal_ocr_text` |
| `reg_no` | optional str | detected registration number |
| `student_name` | optional str | detected student name |
| `choice_rule` | optional str | e.g. `best_N_of_M` |
| `choice_options` | optional dict | compulsory vs best-N mark breakdown |
| `created_at` | datetime | ISO timestamp |
| `timestamp` | float | file mtime (added by `GET /results/{job_id}`) |

`QuestionGrade`:

| Field | Type | Notes |
| --- | --- | --- |
| `question_id` | str | ≥ 1 char |
| `question_text` | str | ≤ 2000 chars |
| `marks_awarded` | float | ≥ 0 |
| `max_marks` | float | > 0 |
| `confidence` | float | 0–1 |
| `feedback` | str | ≤ 1000 chars |
| `criterion_scores` | `dict[str, float]` | |
| `section` | optional str | |
| `part` | optional str | |
| `is_optional` | optional bool | |

`GradeResult` computed helpers: `is_pass` (percentage ≥ 40), `letter_grade` (A+ / A / B+ / B / C / D / F).

### Error responses
All errors return `{"detail": "<message>"}`:

| Status | When |
| --- | --- |
| 401 | missing/invalid/expired bearer token; WS close code 4001 |
| 400 | empty file, unsupported image format, no files / no valid images for batch, cannot open image |
| 404 | result/job not found, image not found, database missing (`/sync/export`), unknown batch |
| 500 | inference failure, result validation failure, sync import failure |

### Sync import/export

`GET /sync/export` — streams `database.db` as `application/x-sqlite3`, filename `database.db`; 404 if missing.

`POST /sync/import` — accepts `UploadFile`, replaces `database.db` wholesale via `shutil.copyfileobj` over the existing file; returns `{message, filename, status: "success"}`; 500 on failure. Import is destructive/non-merge (no validation, no backup, no conflict resolution) — a documented gap.

---

## 5. Drift Prevention

- This document (`docs/API_CONTRACT.md`) is the single source of truth for the web/mobile API contract.
- Any endpoint change (add, remove, or alter method/path/auth/request/response) must be reflected here **before** implementation.
- `mobile/src/api/client.ts` must match the web routes in `main.py`: same base paths, same auth header (`Authorization: Bearer <token>`), same multipart fields, same response shapes.
- Mobile token is stored in `expo-secure-store` and sent on every state-changing request; web target state applies `Depends(verify_token)` to all data/state routes.
- Open routes are limited to `/`, `/health`, `/hardware`, `/sentry-debug`; everything else — including `/sync/*` — is gated in the target state.
- FastAPI emits OpenAPI from the Pydantic schemas and route decorators; keep `main.py` schemas (`GradeRequest`, `GradeResult`, `QuestionGrade`, `GradingRubric`, `RubricCriteria`, `PairRequest`) in sync with this document and with `mobile/src/types`.
