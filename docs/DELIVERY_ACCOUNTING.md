# Delivery Accounting — Inscrona

Comprehensive audit of whether everything the user has asked for across old chats has actually been delivered. Evidence is cited by `file:line` throughout.

---

## 1. Stated Goals vs Deliverables (table)

| # | User intent | Status | Evidence (file:line) | Notes |
|---|-------------|--------|----------------------|-------|
| 1 | Cloud-sync via `/sync/export` and `/sync/import` endpoints | **Partial** | `sync.py:10-38` defines both endpoints; `main.py:32` imports `sync_router`; `main.py:220` registers it; `tests/test_sync.py` exists. | Endpoints exist and are wired in, but import is destructive/non-merge with no validation or backup (SPEC.md §4 GAP). Not production-grade sync. |
| 2 | Minimalist white/gray Google Docs style UI (`templates/index.html`) | **Delivered** | `templates/index.html` exists; `main.py:188-189` serves it via `GET /`; `DESIGN.md` defines Google-Docs-inspired tokens; `AGENTS_CONFIG.md` maps design to `DESIGN.md`. | UI present and styled per `DESIGN.md`. README still references `notion.design.md` (legacy), but `DESIGN.md` is the current standard. |
| 3 | Sentry SDK fix (`send_default_pii` / `profiles_sample_rate` removal) | **Not Delivered** | `main.py:66-69`: `sentry_sdk.init(dsn=SENTRY_DSN,)` — no `send_default_pii=False`, no `profiles_sample_rate` removal. DSN is hardcoded. | `RISKS.md:57-59` flags hardcoded DSN + `send_default_pii=True` as a P0 risk. Fix not applied. |
| 4 | Sync test suite (`tests/test_sync.py` passing) | **Delivered** | `tests/test_sync.py` contains `test_sync_export` and `tests/test_sync.py:15` `test_sync_import`. `skills/inscrona-sync-architecture/SKILL.md` points to it for verification. `PROGRESS.md:63` reports "30 passed unit and integration tests". | Test file exists and is referenced as the sync verification target. |
| 5 | Manual grading test of 3 sample sheets | **Not Delivered** | No `test_sheet_*` files found anywhere in repo (glob returned none). No mention of a 3-sheet manual grading test in `PROGRESS.md`, `README.md`, or `tests/`. | Not evidenced. |
| 6 | README.md sync documentation | **Delivered** | `README.md:59-60` documents `/sync/export` (GET) and `/sync/import` (POST) in the API Endpoints table. | Present. |
| 7 | Mobile app (React Native/Expo) buildable | **Partial** | `mobile/package.json`, `mobile/eas.json`, `mobile/app.config.ts`, and full `mobile/src/` + `mobile/app/` source exist. | Code is present and configured, but buildability is unverified. Known dependency concern: `@sentry/react-native@~5.20.0` (`mobile/package.json:31`) is old relative to Expo 51 / `expo-sentry` plugin (`mobile/app.config.ts:47`). Not actually compiled/EAS-built in this audit. |
| 8 | Cross-platform ecosystem (web workstation + mobile companion) | **Partial** | `ARCHITECTURE.md:1` diagram shows Web + Mobile + FastAPI; `ECOSYSTEM_PLAN.md:2` defines the Distributed Pair. | Both sides exist, but `ARCHITECTURE.md:1` explicitly notes "Clients (no shared contract)" — web routes are open, mobile routes are token-gated, no shared schema. Not a unified contract. |
| 9 | Consumer & teacher workflows (capture → grade → review) | **Delivered** | `ECOSYSTEM_PLAN.md:1-2` documents Capture (mobile) → Analysis (hybrid AI) → Review (desktop). `PROGRESS.md` Tasks 1-12 verify each stage end-to-end. | Documented and verified via PROGRESS.md task completions. |
| 10 | 14 antigravity skills mapped | **Not Delivered** | `skills/` contains only 3 SKILL.md files: `inscrona-grading-pipeline`, `inscrona-design-system`, `inscrona-sync-architecture`. The 14 antigravity skills (`be-ambitious`, `unslop`, `hallmark`, `make-interfaces-feel-better`, `competition-validation-first`, `benchmark-optimization-loop`, `eval-harness`, `zero-hallucination-coder`, `council`, `skill-scout`, `grill-me`, `systematic-debugging`, `verification-before-completion`, `karpathy-guidelines`) have **no** `SKILL.md` files. | Skills are name-dropped in `AGENTS_ORCHESTRATION.md`, `prompts/awesome/*.md`, but none exist as adoptable skill definitions in `skills/`. |
| 11 | 10 core domain agents listed (11 incl. Council Lead) | **Not Delivered** | The named agents (Superpowers, Impeccable, Anthropic Skills, Karpathy, Ponytail, UI UX Pro Max, Taste, Archify, HyperFrames, Humanizer, ECC) appear only as role-flavor text in `prompts/awesome/implementation_prompt.md:6`, `planning_prompt.md:6`, `qa_prompt.md:6`. No actual agent definitions, skills, or owning artifacts exist for them. Only Council Lead / Planner / Implementer / QA are real roles (`AGENTS_ORCHESTRATION.md`, `AGENTS_CONFIG.md`). | Name-dropped only; no concrete agent infrastructure. |
| 12 | Anti-slop UI libraries strategy (Park UI + Magic UI/Aceternity) | **Partial** | `implementation_prompt.md:16` and `AGENTS_ORCHESTRATION.md:21` state the strategy; `DESIGN.md` "Do/Don't" says no heavy UI libraries. | Stated in docs, but no Park UI / Magic UI / Aceternity components are installed or used. `templates/index.html` is plain HTML/Tailwind. Strategy is rhetorical, not implemented. |
| 13 | `voltagent/awesome-design-md` → `DESIGN.md` | **Delivered** | `DESIGN.md` exists; `AGENTS_CONFIG.md:10` explicitly: "Design System | `DESIGN.md` | ... (replaces voltagent/awesome-design-md)". `docs/REPO_AUDIT.md:11` confirms adoption. | Adopted. |
| 14 | `cursor/plugins` → `.cursor-plugin/plugin.json` | **Delivered** | `.cursor-plugin/plugin.json` exists with `inscrona` name, commands, rules, and skills. `AGENTS_CONFIG.md:10` maps editor plugins to `.cursor-plugin/`. | Adopted. |
| 15 | `google-labs-code/stitch-skills` → `skills/*/SKILL.md` | **Partial** | 3 `SKILL.md` files exist in `skills/`, but they are Inscrona-specific definitions, not adopted stitch-skills content. `AGENTS_CONFIG.md:10` maps agent skills to `skills/*/SKILL.md`. | Mapping exists structurally, but content is home-grown, not from stitch-skills. |
| 16 | `ai-boost/awesome-prompts` → `prompts/awesome/*.md` | **Delivered** | `prompts/awesome/planning_prompt.md`, `implementation_prompt.md`, `qa_prompt.md` all exist. `ECOSYSTEM_PLAN.md:32-36` maps agents to these artifacts. | Adopted. |
| 17 | `<global_peak_protocol>` mandates (Pre-Flight, Clarity Gate, Outside Judge) | **Partial** | `SPEC.md:5` now contains the full Pre-Flight Contract (read AGENTS_CONFIG.md, SPEC.md, skills/; Clarity Gate; Outside Judge). All three `prompts/awesome/*.md` mandate Pre-Flight. | SPEC.md now exists (was previously missing — see `docs/GAPS.md`). Clarity Gate and Outside Judge are stated in prompts but not enforced or recorded anywhere (no EPIC_PLAN.md, no eval-delta gate artifact). |
| 18 | Council multi-agent framework (Planner → Implementer → QA) | **Delivered** | `AGENTS_ORCHESTRATION.md:3` defines the lifecycle; `AGENTS_CONFIG.md:17-19` configures the 3 roles; `ECOSYSTEM_PLAN.md:39-41` defines the operational protocol. | Framework exists as documentation/orchestration. Not instrumented as executable agents, but the structure is delivered. |
| 19 | `be-ambitious` critique (name-dropped vs implemented) | **Not Delivered** | `docs/BE_AMBITIOUS_CRITIQUE.md` verdict: "Integration status = missing (name-dropped only)". No `skills/be-ambitious/SKILL.md`, no `EPIC_PLAN.md`, no task list references `be-ambitious`. | Confirmed by the critique itself: drives zero observable behavior. |

---

## 2. What is NOT done / gaps

The following gaps are drawn from `docs/GAPS.md` and `docs/BE_AMBITIOUS_CRITIQUE.md`, with priority and owner assigned.

| Priority | Gap | Owner | Source | Evidence |
|----------|-----|-------|--------|----------|
| P0 | SPEC.md previously missing — now exists | Planner | `docs/GAPS.md` §2 | `SPEC.md` is present and complete (read in full). This gap is **closed**. |
| P0 | Web routes lack token-gating | Implementer | `docs/GAPS.md` table | `main.py:256-340,487,817-914` — `/results`, `/results/export.csv`, `/results/{job_id}`, `/grade`, `/grade/batch` have no `Depends(security)`/`verify_token`. |
| P0 | No shared web/mobile API contract | Planner + Implementer | `docs/GAPS.md` table | `ARCHITECTURE.md:1` "Clients (no shared contract)"; web `/results/*` vs mobile `/api/*` diverge; no OpenAPI/shared schema. |
| P0 | `be-ambitious` missing `SKILL.md` and `EPIC_PLAN.md` | Planner | `docs/BE_AMBITIOUS_CRITIQUE.md` gaps 1-2 | `skills/be-ambitious/SKILL.md` does not exist; no `EPIC_PLAN.md`; no task list references `be-ambitious`. |
| P1 | `batch.py` manual `sqlite3`, no migrations | Implementer | `docs/GAPS.md` §2 | `batch.py:6` imports `sqlite3`; inline `CREATE TABLE`/`ALTER` in `_ensure_db` and per-operation `sqlite3.connect(...)` blocks (`batch.py:20-32,54-171`); no migration framework, no schema version table. |
| P1 | Outside Judge eval-delta gate missing | QA | `docs/GAPS.md` table | `main.py:45` comment references an "eval-delta gate" but no artifact exists (`tests/eval_delta.py` or `scripts/eval_delta.py` missing). |
| P1 | `sync.py` import is destructive/non-merge | Implementer | `docs/GAPS.md` §1 (severity P1) / SPEC.md §4 | `sync.py:26-30` uses `shutil.copyfileobj` to overwrite `database.db` wholesale; no validation, no backup, no non-destructive option. |
| P2 | Clarity Gate not enforced/recorded | Planner | `docs/GAPS.md` table | Stated in all three `prompts/awesome/*.md`; no evidence it is enforced or recorded (no log of clarifying questions posed). |
| — | 14 antigravity skills missing as `SKILL.md` files | Planner | `docs/BE_AMBITIOUS_CRITIQUE.md` gap 1 | Only 3 skill definitions exist; 11 of 14 antigravity skills have no `SKILL.md`. |
| — | 10 core domain agents not instantiated | Council Lead | `docs/BE_AMBITIOUS_CRITIQUE.md` | Named only in prompts; no agent definitions or owning artifacts. |
| — | Anti-slop UI strategy not implemented (Park UI / Magic UI) | Implementer | `docs/BE_AMBITIOUS_CRITIQUE.md` tension | Strategy stated but no Park UI/Magic UI components installed or used. |
| — | Sentry SDK `send_default_pii` / hardcoded DSN not fixed | Implementer | `RISKS.md:57-59` | `main.py:66-69` hardcoded DSN, no `send_default_pii=False`. |
| — | Manual grading test of 3 sample sheets missing | QA | Assignment requirement | No `test_sheet_*` files; no manual grading test evidence. |

---

## 3. Files created/modified inventory

### Config
- `.cursor-plugin/plugin.json` — adopted; IDE entrypoint with commands, rules, skills (`cursor/plugins` → `.cursor-plugin/plugin.json`).

### Docs
- `AGENTS_CONFIG.md` — source mapping standards + 3 agent role configs.
- `AGENTS_ORCHESTRATION.md` — council Planner → Implementer → QA lifecycle; antigravity skill mapping.
- `ECOSYSTEM_PLAN.md` — cross-platform architecture, consumer/teacher workflows, agent-to-prompt mapping.
- `ARCHITECTURE.md` — system overview, components, data strategy; documents "no shared contract" gap.
- `DESIGN.md` — design tokens, Google Docs aesthetic, component specs (`voltagent/awesome-design-md` → `DESIGN.md`).
- `SPEC.md` — pre-flight spec (scope, auth model, API contract, data schema, Pre-Flight/Clarity Gate/Outside Judge). **Was previously missing; now present.**
- `docs/GAPS.md` — gap analysis vs `<global_peak_protocol>` with P0/P1/P2 priorities.
- `docs/REPO_AUDIT.md` — external source adoption audit.
- `docs/BE_AMBITIOUS_CRITIQUE.md` — critique that `be-ambitious` is name-dropped only.
- `README.md` — operator quick start, API endpoint table including `/sync/export` and `/sync/import`.
- `mobile/README.md` — mobile app features, pairing, EAS build, offline behavior.

### Prompts
- `prompts/awesome/planning_prompt.md` — Strategic Planner role, Pre-Flight + Clarity Gate, antigravity skills.
- `prompts/awesome/implementation_prompt.md` — Tactical Implementer role, anti-slop UI strategy (Park UI + Magic UI).
- `prompts/awesome/qa_prompt.md` — QA Specialist role, Outside Judge, metric-driven validation.
- Legacy prompts also present: `prompts/qa.md`, `prompts/implementation.md`, `prompts/planning.md`, `prompts/coding_assistant.md`.

### Skills
- `skills/inscrona-grading-pipeline/SKILL.md` — grading pipeline skill (batch.py, SQLite WAL, tests/test_batch_engine.py).
- `skills/inscrona-design-system/SKILL.md` — design system skill (DESIGN.md, Inter/JetBrains Mono, minimalist primitives).
- `skills/inscrona-sync-architecture/SKILL.md` — sync architecture skill (sync.py endpoints, tests/test_sync.py).
- **Missing:** `skills/be-ambitious/SKILL.md` and the other 13 antigravity skills; no domain-agent skills.

### Plugin
- `.cursor-plugin/plugin.json` — `inscrona` plugin (v0.1.0), `run-grading` command, rules/skills references.

### Source
- `main.py` — FastAPI app (~1437 lines), Sentry init (`main.py:66-69`), auth (`security`, `verify_token`), web routes open, mobile `/api/*` token-gated, `/sync` router registered, `/sentry-debug` unconditional.
- `sync.py` — `/sync/export` (GET) and `/sync/import` (POST); import is destructive overwrite.
- `batch.py` — `StagedBatchManager`, manual `sqlite3`, inline DDL, no migrations.
- `cloud_api.py`, `blocks.py`, `local_ocr.py`, `hardware.py` — inference pipeline modules.

### Tests
- `tests/test_sync.py` — sync export/import tests (referenced by sync-architecture SKILL).
- `tests/test_batch_engine.py`, `tests/test_batch_pipeline_e2e.py`, `tests/test_batch_endpoints.py` — batch pipeline tests.
- `tests/test_json_repair.py`, `tests/test_hardware_dispatch.py`, `tests/test_colab_adapter.py`, `tests/test_cloud_api.py`, `tests/test_block_coordinates.py` — additional unit/integration tests.

---

## 4. Honest verdict

Inscrona is a genuinely functional local-first AI grading workstation: the FastAPI backend (`main.py`) grades handwritten answer sheets via GLM-OCR → Llama 3.2:3b sequentially, serves a styled web UI (`templates/index.html`), exposes CSV export, pairing, and `/sync/export`/`/sync/import` endpoints, and has a React Native/Expo mobile companion (`mobile/`) with QR pairing and WebSocket progress. The core pipeline is verified end-to-end in `PROGRESS.md` (Tasks 1–12), and `SPEC.md` — previously a blocking gap — now exists as the pre-flight single source of truth.

However, the delivery is far from complete. The `be-ambitious` skill and the 14 antigravity skills are name-dropped but not implemented; no `EPIC_PLAN.md` exists and `be-ambitious` drives zero observable behavior. The 10 core domain agents are mentioned only as flavor text in prompts, with no agent definitions. Web routes remain unprotected while mobile routes are token-gated, and there is no shared web/mobile API contract — a P0 gap the architecture doc itself admits ("no shared contract"). `batch.py` manages SQLite schema with manual `sqlite3` and no migrations. The Sentry SDK is initialized with a hardcoded DSN and no `send_default_pii=False`. The `sync.py` import is destructive and unvalidated. The Clarity Gate and Outside Judge eval-delta gate are stated in prompts but never enforced or recorded. And there is no evidence of a manual grading test of 3 sample sheets.

Bottom line: the **runtime grading MVP is delivered**, but the **council framework, skill system, auth, API contract, migrations, and Sentry hardening are largely rhetorical or partial**. What exists works; what was promised as a governed, multi-agent, skill-driven ecosystem is mostly scaffolding without substance. Nothing here is production-ready for multi-user or cross-device sync without closing the P0 gaps first.

---

Report written to `docs/DELIVERY_ACCOUNTING.md`.