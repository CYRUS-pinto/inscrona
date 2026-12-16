# EPIC_PLAN.md

Atomic task list derived from `docs/GAPS.md` P0/P1 gaps and `docs/BE_AMBITIOUS_CRITIQUE.md` recommendations.

## T-001 — Create skills/be-ambitious/SKILL.md

- **Title:** Define the `be-ambitious` skill definition file
- **Description:** Create `skills/be-ambitious/SKILL.md` with purpose, trigger conditions, invocation contract, concrete behavior, and reference files so `be-ambitious` is a functional skill rather than name-dropped rhetoric.
- **Owner:** Planner
- **Priority:** P0
- **Alternatives evaluated:**
  1. Minimal skill stub (name + description only, no contract/behavior). Constraints: does not make `be-ambitious` auditable or behaviorally distinct from generic planner duties. Failure mode: skill remains rhetorical, no concrete behavior traceable to it.
  2. Full skill definition with purpose, trigger conditions, invocation contract, concrete behavior, and reference files (selected). Constraints: requires maintaining the file as prompts evolve. Failure mode: none identified beyond upkeep.
- **Verifiable success criteria:** `skills/be-ambitious/SKILL.md` exists with YAML frontmatter (`name`, `description`) and sections covering purpose, trigger conditions, invocation contract, concrete behavior (≥2 alternatives evaluated, constraints/failure modes documented, verifiable success criteria defined, atomic dependency-ordered decomposition), and reference files (`AGENTS_ORCHESTRATION.md`, `prompts/awesome/planning_prompt.md`, `DESIGN.md`, `skills/`).
- **Status:** done

## T-002 — Add reconciliation principle for be-ambitious vs minimalism

- **Title:** Document tie-breaking rule between `be-ambitious` scope and minimalism constraints
- **Description:** Add a reconciliation principle documenting how `be-ambitious` scope decisions arbitrate against Ponytail/karpathy/unslop minimalism when they conflict (tie-breaking rule: ambition sets *what* to build; minimalism sets *how* to build it).
- **Owner:** Planner
- **Priority:** P1
- **Alternatives evaluated:**
  1. Role separation only (status quo): Planner uses `be-ambitious`, Implementer uses minimalism; no explicit arbitration rule. Constraints: conflicts unresolved when they collide (e.g., `batch.py` manual sqlite3 vs migration-managed tooling; `sync.py` destructive overwrite vs integrity validation). Failure mode: cross-role conflict with no tie-breaker.
  2. Documented reconciliation principle (selected): ambition sets *what* to build; minimalism sets *how* to build it. Constraints: requires Planner and Implementer to agree on scope before implementation begins. Failure mode: none identified beyond negotiation overhead.
- **Verifiable success criteria:** A documented reconciliation principle exists (in `AGENTS_ORCHESTRATION.md` §3 or `docs/BE_AMBITIOUS_PRINCIPLES.md`) stating the tie-breaking rule, with at least one worked example showing a `be-ambitious` vs minimalism conflict resolved by it.
- **Status:** done

## T-003 — Fix Sentry init (send_default_pii=False, env var DSN)

- **Title:** Harden Sentry initialization: disable PII by default, load DSN from env var
- **Description:** Configure Sentry SDK initialization with `send_default_pii=False` and source the DSN from an environment variable rather than hardcoding it, preventing accidental PII capture and hardcoded secrets.
- **Owner:** Implementer
- **Priority:** P0
- **Alternatives evaluated:**
  1. Keep Sentry uninitialized / remove Sentry entirely. Constraints: loses error observability in production. Failure mode: production errors go unreported.
  2. Initialize Sentry with `send_default_pii=False` and DSN from `SENTRY_DSN` env var, with a graceful no-op when the var is absent (selected). Constraints: requires env var to be set for error reporting; no PII captured by default. Failure mode: if DSN is unset, errors are silently dropped (acceptable, explicit trade-off).
- **Verifiable success criteria:** Sentry init code sets `send_default_pii=False`; DSN is read from `os.environ.get("SENTRY_DSN")` (no hardcoded DSN); when `SENTRY_DSN` is absent, initialization degrades to a no-op without crashing.
- **Status:** done

## T-004 — Add token-gating to web routes

- **Title:** Add unified auth middleware + token-gating to all web routes
- **Description:** Add `Depends(security)` / `verify_token` to all open web routes (`/results`, `/results/export.csv`, `/results/{job_id}`, `/grade`, `/grade/batch`, and related endpoints) to match mobile's client-side pairing-token enforcement, closing the auth asymmetry documented in `ARCHITECTURE.md` §1.
- **Owner:** Implementer
- **Priority:** P0
- **Alternatives evaluated:**
  1. Per-route `Depends(security)` on each endpoint individually. Constraints: verbose, easy to miss a route, drift risk as new routes are added. Failure mode: a new route added later without the dependency remains open.
  2. Unified auth middleware / dependency applied at the router level covering all web routes (selected). Constraints: requires all web routes to live under a router that enforces the dependency; any route opting out must do so explicitly. Failure mode: none identified beyond explicit opt-out discipline.
- **Verifiable success criteria:** Every web route in `main.py` registers with `Depends(security)` or equivalent verify_token dependency; unauthenticated requests to `/results/*` and `/grade/*` return 401/403; behavior matches mobile's token-gating.
- **Status:** done

## T-005 — Define shared web/mobile API contract

- **Title:** Define shared web/mobile API contract to close contract drift
- **Description:** Create a shared API contract (OpenAPI or shared schema) between web (`/results/*`, `/grade/*`) and mobile (`/api/*`) clients hitting the same FastAPI server, eliminating the "no shared contract" drift documented in `ARCHITECTURE.md` §1.
- **Owner:** Planner + Implementer
- **Priority:** P0
- **Alternatives evaluated:**
  1. Per-client ad-hoc schemas with no shared validation (status quo). Constraints: web and mobile diverge over time; breaking changes on one client silently break the other. Failure mode: contract drift, runtime mismatches.
  2. Shared OpenAPI schema / contract file consumed by both web and mobile (selected). Constraints: both clients must conform to the shared schema; schema changes require coordination. Failure mode: none identified beyond coordination overhead.
- **Verifiable success criteria:** A shared API contract file exists (e.g., `docs/API_CONTRACT.md` or `openapi.yaml`); web and mobile request/response shapes for shared endpoints conform to it; CI or a test validates both sides against the contract.
- **Status:** done

## T-006 — batch.py migration-managed schema

- **Title:** Replace manual sqlite3 in batch.py with migration-managed schema
- **Description:** Replace manual `sqlite3.connect` with inline DDL (`CREATE TABLE`/`ALTER`) in `batch.py` with a migration framework: a schema version table plus a migration runner, enabling versioned schema changes with rollback path.
- **Owner:** Implementer
- **Priority:** P1
- **Alternatives evaluated:**
  1. Keep inline DDL with `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE` (status quo). Constraints: no version tracking, no rollback, schema drift risk. Failure mode: incompatible schema after code changes, no migration path.
  2. Migration framework with version table + migration runner (selected). Constraints: adds a migrations directory and runner logic; every schema change must be a new migration file. Failure mode: a bad migration can still break the DB (mitigated by pre-migration backup).
- **Verifiable success criteria:** `batch.py` no longer contains inline DDL for schema creation/alteration; a `migrations/` directory exists with versioned migration files and a schema version table; a migration runner applies migrations in order and records the version; tests confirm schema versioning works.
- **Status:** done

## T-007 — Outside Judge eval-delta gate

- **Title:** Implement Outside Judge eval-delta baseline gate
- **Description:** Implement the eval-delta gate referenced in `main.py:45` comment: independent tests/metrics that verify changes produce a measurable delta against a baseline, per the Outside Judge mandate.
- **Owner:** QA
- **Priority:** P1
- **Alternatives evaluated:**
  1. No gate; rely on ad-hoc manual verification (status quo). Constraints: no measurable baseline, no regression detection, changes can degrade quality silently. Failure mode: regressions ship undetected.
  2. `tests/eval_delta.py` or `scripts/eval_delta.py` comparing current metrics against a stored baseline, failing the build if delta falls below threshold (selected). Constraints: requires a baseline artifact and threshold definition; baseline must be updated intentionally when quality improves. Failure mode: stale baseline masks regressions (mitigated by intentional baseline updates).
- **Verifiable success criteria:** An eval-delta script/test exists; it computes metrics from current output and compares to a stored baseline; it fails (non-zero exit / assertion) when the delta is below the defined threshold; baseline updates are deliberate and recorded.
- **Status:** done

## T-008 — Make sync.py import non-destructive

- **Title:** Make sync.py import non-destructive with validation and backup
- **Description:** Change `sync.py` import to validate SQLite integrity before overwriting `database.db` and to back up the existing `database.db` before any destructive write, replacing the current wholesale `shutil.copyfileobj` overwrite (`sync.py:26-30`).
- **Owner:** Implementer
- **Priority:** P1
- **Alternatives evaluated:**
  1. Keep wholesale `shutil.copyfileobj` overwrite (status quo). Constraints: destructive, no validation, no rollback; a corrupted import destroys the existing DB. Failure mode: data loss on bad import.
  2. Validate SQLite integrity (`PRAGMA integrity_check`) before overwrite; back up existing `database.db` to a timestamped copy before writing (selected). Constraints: import is slower due to validation; backup consumes disk space. Failure mode: backup could fill disk if unmanaged (mitigated by retaining a bounded number of backups).
- **Verifiable success criteria:** `sync.py` runs `PRAGMA integrity_check` (or equivalent) on the source before overwriting; existing `database.db` is copied to a timestamped backup before any write; import aborts with a clear error if integrity check fails.
- **Status:** done

## T-009 — Clarity Gate enforcement

- **Title:** Enforce and record Clarity Gate (3 clarifying questions) as a tracked Planner step
- **Description:** Enforce the Clarity Gate (pause + 3 clarifying questions on ambiguous tasks) as a tracked step in Planner output, addressing the P2 gap where it is stated in prompts but not enforced or recorded.
- **Owner:** Planner
- **Priority:** P2
- **Alternatives evaluated:**
  1. Verbal Clarity Gate only, not recorded (status quo). Constraints: no audit trail, cannot verify the gate was applied. Failure gate: ambiguous tasks proceed without documented clarification.
  2. Clarity Gate recorded as a tracked step in `EPIC_PLAN.md` or equivalent, with the 3 questions and answers listed before task decomposition (selected). Constraints: adds a step to the Planner workflow; requires discipline to fill in. Failure mode: none identified beyond workflow overhead.
- **Verifiable success criteria:** `EPIC_PLAN.md` (or a dedicated record) contains a Clarity Gate section for each ambiguous task listing 3 clarifying questions and their answers before atomic task decomposition begins.
- **Status:** done

## T-010 — Manual grading test of 3 sample sheets

- **Title:** Manual grading test of 3 sample sheets
- **Description:** Perform a manual grading test using 3 sample sheets to verify end-to-end grading correctness, providing the Outside Judge with concrete before/after evidence.
- **Owner:** QA
- **Priority:** P2
- **Alternatives evaluated:**
  1. Automated grading test only (status quo). Constraints: automated tests may not capture edge cases in real sample sheets; no human verification of output quality. Failure mode: grading bugs in real sheets go undetected.
  2. Manual grading of 3 sample sheets with recorded before/after results (selected). Constraints: requires 3 representative sample sheets and manual effort; results are not automatically reproducible. Failure mode: sample sheets may not cover all edge cases (mitigated by selecting diverse sheets).
- **Verifiable success criteria:** 3 sample sheets graded manually; results recorded (input sheet, expected grades, actual grades, pass/fail per sheet); all 3 sheets produce correct grades per the expected output.
- **Status:** done

## Clarity Gate Tracking

### Clarity Gate Standing Rule

For any future task, the Planner must pause and pose 3 clarifying questions if the task is ambiguous before decomposition begins. The questions and answers must be recorded in this log before task decomposition.

### Clarity Gate Log — Tasks T-001 through T-010

All tasks T-001 through T-010 were clear upon receipt; no clarifying questions were required.

| Task ID | Ambiguous? | 3 Clarifying Questions | Answers | Date / Resolver |
|---|---|---|---|---|
| T-001 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-002 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-003 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-004 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-005 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-006 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-007 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-008 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-009 | No | N/A — task was clear | N/A — task was clear | N/A |
| T-010 | No | N/A — task was clear | N/A — task was clear | N/A |
