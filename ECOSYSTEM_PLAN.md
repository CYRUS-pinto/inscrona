# ECOSYSTEM_PLAN.md: The Inscrona Multi-Agent Paradigm

This document defines the strategic ecosystem for Inscrona, governing the interplay between teachers, mobile devices, local workstations, and autonomous coding agents.

## 1. Consumer & Teacher Workflows

Teachers interact with Inscrona through a seamless **Physical-to-Digital Loop**:

1.  **Capture (Mobile/PWA):** Teachers use the mobile app (React Native/Expo) to scan physical answer sheets. Focus: high-fidelity, edge-aware image capture with immediate local processing/preview.
2.  **Analysis (Hybrid AI Pipeline):** Papers are queued. Small models run locally on the workstation for speed; complex OCR/grading bursts to Colab/Cloud GPU if necessary.
3.  **Review (Desktop Workstation):** Teachers view full grading results on the desktop app. Interface: minimalist, high-density, Google Docs-style dashboard for fast scan/verification.

## 2. Cross-Platform Architecture

Inscrona operates as a **Distributed Pair**:

*   **Workstation (The Brain):** FastAPI server on the teacher's local machine (`main.py`). Manages SQLite (WAL mode for concurrency), batch processing, and inference.
*   **Mobile (The Sensor):** React Native/Expo client paired to the Workstation.
*   **Data Sync (Integrity Layer):** Atomic database state management via `/sync/export` and `/sync/import` endpoints in `sync.py`.

## 3. Craft & Quality Standards

Refer to the following artifacts for mandatory standards:
*   **Design/UI:** See `DESIGN.md` for Hallmark aesthetic and component library usage (Tailwind/Park/Magic UI).
*   **Coding Standards:** See `skills/*/SKILL.md` and `prompts/awesome/*.md` for "unslop" guidelines and "zero-hallucination" requirements.
*   **Execution:** Adhere to `karpathy-guidelines` (surgical diffs).

## 4. Agent Roles & Awesome-Prompts Mapping

Agents operate under strict specialization, referencing `AGENTS_CONFIG.md` for configuration.

| Agent | Role | Awesome-Prompt Artifact |
| :--- | :--- | :--- |
| **Planner** | Council Chair | `prompts/awesome/planning_prompt.md` |
| **Implementer** | Master Craftsperson | `prompts/awesome/implementation_prompt.md` |
| **QA** | Auditor | `prompts/awesome/qa_prompt.md` |

### Operational Protocol
1.  **Council Meeting:** `Planner` defines an epic-task breakdown.
2.  **Surgical Execution:** `Implementer` applies changes based on `Planner` roadmap, `DESIGN.md`, and relevant `skills/*/SKILL.md`.
3.  **Rigorous Audit:** `QA` verifies the fix matches the success criteria defined by `Planner`.
