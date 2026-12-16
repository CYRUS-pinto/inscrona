# `be-ambitious` Skill Critique — Inscrona

Critique of whether `be-ambitious` drives concrete behavior or is merely name-dropped, prepared by the Council Lead.

## Integration status: missing (name-dropped only)

| Evidence | File:line | What it says |
|---|---|---|
| Planner Antigravity Skill | `AGENTS_ORCHESTRATION.md:9` | Strategic Planner lists `council`, `be-ambitious` as primary skills |
| Ambitious goalsetting | `AGENTS_ORCHESTRATION.md:25` | "Use `be-ambitious` to define the most impactful path, then decompose into atomic units" |
| Alternative paths | `AGENTS_ORCHESTRATION.md:37` | "Planner defines success criteria + alternative paths (`be-ambitious`)" |
| Skill integration | `prompts/awesome/planning_prompt.md:10` | Lists `council, be-ambitious, skill-scout, competition-validation-first, grill-me` under Antigravity Skills Integration |
| Architectural decomposition | `prompts/planning.md:15` | "Utilize `council` and `be-ambitious` for high-level architectural decomposition" |
| Skill definition file | `skills/*/` | **None.** `skills/` contains only `inscrona-sync-architecture/`, `inscrona-design-system/`, `inscrona-grading-pipeline/`. No `be-ambitious/SKILL.md` |
| EPIC_PLAN.md artifact | — | **Does not exist.** `AGENTS_ORCHESTRATION.md:1` (workflow step 1) says Planner outputs `EPIC_PLAN.md` (atomic tasks), but no such file is present in the repo |
| Task lists wired to be-ambitious | — | **None found.** No task list, epic, or backlog references `be-ambitious` |

**Verdict:** `be-ambitious` is name-dropped in orchestration docs and planner prompts, but there is no skill definition, no owning artifact, and no concrete behavioral specification. Integration status = **missing**.

## Concrete behavior driven by `be-ambitious`

None that can be attributed specifically to `be-ambitious`. The behaviors commonly associated with it — decomposition into atomic units, defining the most impactful path, evaluating trade-offs — appear in the planner prompts as general Planner duties, not as `be-ambitious`-specific behavior:

- `prompts/awesome/planning_prompt.md` Execution Workflow (decomposition, trade-off evaluation, verifiable spec) is generic Planner behavior, not tied to `be-ambitious`.
- `prompts/planning.md` Goals/Constraints (atomic decomposition, surface assumptions, alternatives required, verifiable success, dependency audit) are likewise generic Planner constraints.

No diff, no task list, no EPIC_PLAN.md, and no skill implementation can be traced to `be-ambitious`. It drives zero observable behavior today.

## Tension with minimalism skills (`unslop` / `karpathy-guidelines` / Ponytail)

**Surface tension exists but is structurally papered over by role separation, not reconciled by principle.**

| Axis | `be-ambitious` (planner) | `unslop` / karpathy / Ponytail (implementer) |
|---|---|---|
| Aim | Architectural elegance/scale; most impactful path | Minimalism, stdlib first, no bloat, YAGNI |
| Output | Atomic high-value units, ambitious scope | Surgical diffs, delete deadweight, boring solutions |
| Where it lives | `AGENTS_ORCHESTRATION.md` Strategic Planner | `AGENTS_ORCHESTRATION.md` Tactical Implementer; `DESIGN.md` Do/Don't |

`AGENTS_ORCHESTRATION.md` separates the two by role: the Planner uses `be-ambitious`/`council` for scope and decomposition; the Implementer uses `unslop`, `hallmark`, `karpathy-guidelines` for minimalist code. This keeps them from colliding in practice, but it is a **separation of concerns, not a reconciliation**.

**The conflict is unresolved:** there is no documented tie-breaking rule for when the "most impactful path" (be-ambitious) conflicts with "stdlib first / no bloat" (Ponytail/karpathy). For example:
- `batch.py` uses manual `sqlite3` with inline DDL (`docs/GAPS.md` P1 gap) — an ambitious/custom pipeline that conflicts with "use standard, migration-managed tooling."
- `sync.py` overwrites `database.db` wholesale (`docs/GAPS.md` P1) — destructive simplicity that conflicts with "architectural elegance/scale" (no integrity validation, no rollback).

These are exactly the kind of cross-role conflicts `be-ambitious` vs minimalism should arbitrate, but no arbitration principle exists.

## Gaps (what's missing to make `be-ambitious` real, not rhetorical)

1. **No skill definition.** `skills/be-ambitious/SKILL.md` does not exist. `be-ambitious` has no functional definition, inputs, outputs, or invocation contract (contrast with `skills/inscrona-*/SKILL.md` which are adopted per `AGENTS_CONFIG.md`).
2. **No owning artifact.** No `EPIC_PLAN.md` exists, and no task list/backlog references `be-ambitious`. The skill is not wired into any deliverable.
3. **No concrete behavior spec.** The prompts describe what a Planner does generally, but nothing specifies what `be-ambitious` uniquely adds beyond the baseline planner workflow.
4. **No minimalism reconciliation.** No documented rule for arbitrating be-ambitious scope against Ponytail/karpathy/unslop constraints when they conflict.
5. **No evidence of alternative evaluation in practice.** `docs/GAPS.md` shows multiple P0/P1 gaps (missing `SPEC.md`, no shared API contract, no web auth, no migrations, no eval-delta gate) — none of these were addressed through a documented "evaluate at least two alternatives" process attributable to `be-ambitious`.

## Recommended next steps

| Priority | Step | Owner | File path |
|---|---|---|---|
| P0 | Create `skills/be-ambitious/SKILL.md` defining the skill: purpose, inputs, outputs, invocation contract, and the concrete behavior it adds (atomic decomposition, impact-path selection, trade-off evaluation with ≥2 alternatives, constraints/failure-mode documentation). | Planner | `skills/be-ambitious/SKILL.md` |
| P0 | Wire `be-ambitious` into an artifact: produce `EPIC_PLAN.md` per `AGENTS_ORCHESTRATION.md:1` (atomic tasks) and reference it from the Planner workflow. | Planner | `EPIC_PLAN.md` |
| P1 | Add a reconciliation principle documenting how `be-ambitious` scope decisions arbitrate against Ponytail/karpathy/unslop minimalism (tie-breaking rule: ambition sets *what* to build; minimalism sets *how* to build it). | Council Lead | `AGENTS_ORCHESTRATION.md` §3 or a new `docs/BE_AMBITIOUS_PRINCIPLES.md` |
| P1 | Require the Planner to record, in `EPIC_PLAN.md` or equivalent, the ≥2 alternatives evaluated plus constraints/failure modes for each epic (making `be-ambitious` behavior auditable). | Planner | `EPIC_PLAN.md` |
| P2 | Close the concrete gaps listed in `docs/GAPS.md` using the `be-ambitious` trade-off framework (e.g., decide shared API contract vs per-client drift; migration-managed `batch.py` vs manual `sqlite3`). | Planner + Implementer | Per `docs/GAPS.md` next steps |
