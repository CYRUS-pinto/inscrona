# docs/GAPS.md — Inscrona Gap Analysis

Factual critique of current project state against the `<global_peak_protocol>` (Pre-Flight / Clarity Gate / Outside Judge mandates, YAGNI/surgical edits, correctness first). Evidence referenced by file and line where possible.

## 1. Gap table vs `<global_peak_protocol>`

| Requirement | Status | Evidence (file/line) | Severity |
|---|---|---|---|
| Pre-Flight: read `AGENTS_CONFIG.md`, `SPEC.md`, and `skills/` before changes | **Missing** | `prompts/awesome/planning_prompt.md:13`, `implementation_prompt.md:1`, `qa_prompt.md:10` all mandate `SPEC.md`; `SPEC.md` does not exist in repo (only referenced externally in `project_notes.md:155-156`) | P0 |
| Clarity Gate: pause + 3 clarifying questions on ambiguous tasks | **Partial** | Stated in all three prompts (`planning_prompt.md`, `implementation_prompt.md`, `qa_prompt.md`); no evidence it is enforced or recorded anywhere | P2 |
| Outside Judge: independent tests/metrics verify changes | **Partial** | `qa_prompt.md` mandates it; `tests/` exists (`test_batch_pipeline_e2e.py`, `test_batch_endpoints.py`, etc.) but no eval-delta/baseline gate referenced; `main.py` references a "eval-delta gate" in a comment (`main.py:45`) with no visible artifact | P1 |
| YAGNI / surgical edits (no bloat, stdlib first) | **Partial** | `DESIGN.md` "Do/Don't" and `karpathy-guidelines` referenced; `sync.py` uses `shutil.copyfileobj` to overwrite `database.db` wholesale (`sync.py:26-30`) — destructive, no migration/validation | P1 |
| Correctness first (no symptom fixes) | **Partial** | `batch.py` uses manual `sqlite3.connect` with inline DDL (`batch.py:6,20-32,54-171`) — no migration management, no schema versioning | P1 |
| Unified auth / token-gating across all routes | **Missing** | Web routes `/results`, `/results/export.csv`, `/results/{job_id}`, `/grade`, `/grade/batch` have no `Depends(security)`/`verify_token` (`main.py:256-340,487,817-914`); mobile enforces pairing token client-side (`mobile/src/store/authStore.ts`, `mobile/src/api/client.ts`); `ARCHITECTURE.md` §1 notes "Clients (no shared contract)" and "web ... open, no auth" vs "mobile ... token-gated*" | P0 |
| Shared web/mobile API contract | **Missing** | `ARCHITECTURE.md` §1 explicitly: "Clients (no shared contract)"; web `/results/*` vs mobile `/api/*` diverge; no OpenAPI/shared schema | P0 |

## 2. Notable gaps to include

### SPEC.md is referenced by prompt pre-flight but does not exist
All three `prompts/awesome/*.md` agents mandate reading `SPEC.md` as part of Pre-Flight (`planning_prompt.md:13`, `implementation_prompt.md:1`, `qa_prompt.md:10`). `SPEC.md` is absent from the repository; `project_notes.md:155-156` only references an external copy at a `Downloads` path. Every agent pre-flight is therefore broken by default.

### Mobile/web API contract drift
`ARCHITECTURE.md` §1 documents "Clients (no shared contract)" with separate `templates/`, `mobile/`, and `test_pipeline.py` clients hitting the same FastAPI server with no shared schema. Web routes are open; mobile routes are token-gated. No OpenAPI or shared contract validation exists to prevent drift.

### Web routes lack token-gating while mobile routes enforce it
Web endpoints (`/results`, `/results/export.csv`, `/results/{job_id}/image`, `/results/{job_id}`, `/grade`, `/grade/batch`, `/grade/batch/{batch_id}`, etc.) in `main.py` register with no `Depends(security)` or `verify_token`. Mobile (`mobile/src/store/authStore.ts`, `mobile/src/api/client.ts`) requires a pairing token stored in `expo-secure-store` and sends it on every request. `ARCHITECTURE.md` §1 confirms the asymmetry.

### batch.py uses manual sqlite3 without migrations
`batch.py` imports `sqlite3` (`batch.py:6`) and manages schema via inline `CREATE TABLE` / `ALTER` statements inside `_ensure_db` and per-operation `sqlite3.connect(...)` blocks (`batch.py:20-32,54-171`). There is no migration framework, no schema version table, and no migration runner — schema drift risk with no rollback path.

## 3. Prioritized next steps

| Priority | Step | Owner | Suggested file path |
|---|---|---|---|
| P0 | Create `SPEC.md` (the missing pre-flight artifact): scope, auth model, API contract, data schema | Planner | `SPEC.md` |
| P0 | Add unified auth middleware + token-gate web routes to match mobile; remove open `/results/*` unauthenticated access | Implementer | `main.py` (web route dependencies) |
| P0 | Define shared web/mobile API contract (OpenAPI or shared schema) to close contract drift | Planner + Implementer | `docs/API_CONTRACT.md` or `openapi.yaml` |
| P1 | Replace manual `sqlite3` in `batch.py` with migration-managed schema (version table + migration runner) | Implementer | `batch.py` + `migrations/` |
| P1 | Implement Outside Judge eval-delta baseline gate referenced in `main.py:45` comment | QA | `tests/eval_delta.py` or `scripts/eval_delta.py` |
| P1 | Make `sync.py` import non-destructive (validate SQLite integrity before overwrite; backup existing `database.db`) | Implementer | `sync.py` |
| P2 | Enforce/record Clarity Gate (3 clarifying questions) as a tracked step in Planner output | Planner | `EPIC_PLAN.md` |
