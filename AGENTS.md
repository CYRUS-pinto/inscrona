# Antigravity Workspace Guide: Inscrona Autonomous Grading System

## Overview
This workspace is the operational hub for **Inscrona**, a local-first autonomous handwritten exam evaluation and speed-grading workstation for university engineering faculty. It runs sequential local vision/LLM inference via Ollama (`glm-ocr` + `llama3.2:3b`, with optional Colab T4 GPU burst), enforces deterministic academic choice rules, and provides a keyboard-driven Notion-styled review workstation with SHA-256 tamper-evident audit trails.

## Agent Documentation & Architecture Specs
The technical specifications, test matrices, and domain briefs for this workspace are maintained in:
- `agent_docs/project_brief.md` — Autonomous grading vision and core capabilities
- `agent_docs/tech_stack.md` — FastAPI, SQLite, Ollama (`glm-ocr` + `llama3.2:3b`), Notion design system, and testing stack
- `agent_docs/testing.md` — Automated pytest suite and visual verification procedures
- `docs/research-Inscrona.md` — Market research and competitive analysis
- `docs/PRD-Inscrona-MVP.md` — Product requirements document
- `docs/TechDesign-Inscrona-MVP.md` — Technical design specification (actual routes, tables, and roadmap)
- `MEMORY.md` — Active development state and architecture decisions
- `REVIEW-CHECKLIST.md` — Quality gate checklist
- `OPENCODE_TASK.md` — Task dispatch board for OpenCode delegation
- `REPO_CLEANUP_PLAN.md` — Pending git/workspace hygiene plan (requires owner approval)

## ECC & Agent Integration
- **Harness**: Antigravity (Google DeepMind)
- **Profile**: developer (Source v2.2.1)
- **Location**: `.agents/`
  - `.agents/rules/`: Standardized coding, security, and workflow rules.
  - `.agents/skills/`: Modular ECC and Vibe skills (verification loops, test-driven dev, delivery gates, etc.).
  - `.agents/workflows/`: Standard agent workflow sequences.
  - `.agents/agents/`: Specialized subagent personas.

## Key Workflows
1. **Verification Loop (`.agents/skills/verification-loop/`)**:
   - Run `uv run pytest -q` and lint checks before asserting completion.
   - Zero regression tolerance; tests run against isolated `tmp_path` fixtures, never live `database.db` or `uploads/`.
2. **Quality Gate (`.agents/workflows/quality-gate.md`)**:
   - Format and lint enforcement across Python (`ruff`) and templates.
3. **Continuous Audit (`ecc doctor --target antigravity`)**:
   - Ensure local skills and manifests remain drift-free.
4. **Task Offload Protocol (`.agents/rules/offload-to-opencode.md`)**:
   - Delegate mechanical implementation tasks (CRUD, tests, boilerplate) to OpenCode CLI (`opencode run --model opencode/muse-spark-1.3-contributor-free`).
   - Reserve Antigravity for architecture, data modeling, planning, and verification.
5. **Local-First Privacy Boundary**:
   - Student scripts (`uploads/`, `results/`, `database.db`) stay local by default. Cloud APIs and Colab burst require explicit opt-in; telemetry (Sentry) is disabled unless `SENTRY_DSN` is explicitly set in the environment.

## Directory Structure
- `main.py`: FastAPI backend, routes, Ollama/Colab orchestration, and printable report generator.
- `batch.py`: Two-phase SQLite batch grading manager (`batches`, `batch_papers`).
- `db_audit.py`: WAL-mode SQLite ledger for multi-page booklets (`paper_pages`) and SHA-256 audit trails (`grading_audit_log`).
- `blocks.py`: Physical ink bounding-box segmentation and OCR loop deduplication.
- `booklet_service.py`: Multi-page answer booklet image/PDF ingestion and <=2000px normalization.
- `local_ocr.py`: Local Ollama `glm-ocr` health probe and extraction wrapper.
- `cloud_api.py`: Optional opt-in cloud vision fallback (disabled by default).
- `hardware.py`: Local GPU/CPU hardware detection and recommended settings.
- `start.py` & `start_worker.py`: Local launcher with pre-flight checks and Colab T4 worker script.
- `templates/index.html`: Single-page Notion-styled Teacher Speed-Grader Workstation UI.
- `tests/`: Automated pytest suite (unit, integration, security, and regression tests).
- `uploads/` & `results/`: Local OCR input images and graded JSON outputs (gitignored).
- `database.db`: Local SQLite database (gitignored; pending untracking per `REPO_CLEANUP_PLAN.md`).
- `.agents/`: ECC agent harness rules and skills configuration.
