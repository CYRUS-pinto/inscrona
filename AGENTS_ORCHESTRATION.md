# AGENTS_ORCHESTRATION.md: Operational Manual

This manual governs the Inscrona Multi-Agent Council. Every initiative follows the **Planner -> Implementer -> QA** lifecycle.

## 1. Council Structure & Role Mapping

| Role | Responsibility | Primary "Antigravity" Skills |
| :--- | :--- | :--- |
| **Strategic Planner** | Epic decomposition, tradeoff analysis. | `council`, `be-ambitious` |
| **Tactical Implementer** | Minimalist code, UI design (Tailwind/Park). | `unslop`, `hallmark`, `karpathy-guidelines` |
| **QA Specialist** | Regression audit, edge-case verification. | `zero-hallucination-coder` |

---

## 2. Operational Frameworks

### Tactical Implementer (UI & Code)
*   **Design Language:** Hallmark aesthetic (minimalist).
*   **CSS Framework:** Tailwind CSS.
*   **Component Strategy:** Park UI (base/headless) + Magic UI (subtle, high-utility effects).
*   **Constraint:** Before implementation, read `DESIGN.md` and relevant `skills/*/SKILL.md` for standards. Use `.cursor-plugin/` as the entrypoint for all IDE-specific plugins.

### Strategic Planner (Initiative Lifecycle)
*   **Process:** Every task must pass through the `council` (Planner review).
*   **Ambitious Goalsetting:** Use `be-ambitious` to define the *most* impactful path, then decompose into atomic units.

### QA Specialist (Verification)
*   **Verification Gate:** Uses `zero-hallucination-coder` to audit AI-generated outputs (OCR/Grading).
*   **Constraint:** If it cannot be tested for zero-hallucinations, it must be redesigned.

---

## 3. The Council Workflow (Actionable)

1.  **Initiation (Planner):**
    *   User input initiates `council`.
    *   Planner defines success criteria + alternative paths (`be-ambitious`).
    *   Planner outputs: `EPIC_PLAN.md` (atomic tasks).

2.  **Execution (Implementer):**
    *   Implementer reads `EPIC_PLAN.md`, `DESIGN.md`, and relevant `skills/*/SKILL.md`.
    *   Writes code applying `unslop` and `karpathy-guidelines`.
    *   UI implementation strictly follows `hallmark` principles using Tailwind + Park/Magic components.

3.  **Audit (QA):**
    *   QA audits against success criteria.
    *   QA runs `zero-hallucination-coder` on AI pipelines.
    *   QA confirms before/after metrics.

---

## 4. Usage Commands (Skill Triggers)

Use these tags in agent prompts to force context switching:
- `[PLANNER]` - Focus on strategy, alternatives, trade-offs.
- `[IMPLEMENTER]` - Focus on code minimization, UI, unsloping, consulting `DESIGN.md` and `skills/`.
- `[QA]` - Focus on tests, hallucinations, regression, metrics.
