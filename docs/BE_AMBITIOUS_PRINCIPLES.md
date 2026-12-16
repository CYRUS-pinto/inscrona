# Be-Ambitious Reconciliation Principle

How `be-ambitious` scope decisions arbitrate against Ponytail/karpathy/unslop minimalism when they conflict.

## 1. The Reconciliation Principle

Ambition sets WHAT to build (scope, impact, most-impactful path); minimalism sets HOW to build it (stdlib first, surgical edits, no bloat, YAGNI).

## 2. Tie-Breaking Rule

When `be-ambitious` (architectural elegance/scale) conflicts with `unslop`/`karpathy-guidelines`/Ponytail (minimalism), the tie-breaker is:

- **Planner** (be-ambitious): defines the most impactful path, atomic tasks, alternatives, success criteria — the WHAT
- **Implementer** (minimalism): chooses the simplest implementation that satisfies the spec — the HOW
- If the Planner's scope cannot be implemented minimally without violating the success criteria, the Planner must **RE-SCOPE** (reduce ambition) — minimalism is the constraint, ambition is the goal within that constraint.

## 3. Worked Example

**Conflict:** `batch.py` uses manual `sqlite3` with inline DDL (`batch.py:_ensure_db`, `init_db`, and per-operation `sqlite3.connect` blocks) to run an ambitious/custom pipeline against `database.db`, while `migrations/runner.py` provides migration-managed tooling (plain SQL files in `migrations/001_initial.sql`, version tracking via `schema_versions`, ordered application). The ambitious path (custom inline DDL, hand-rolled schema management) conflicts with minimalism (use the existing migration-managed, stdlib-only tooling; no new dependencies).

**Resolution:**
- The Planner defines "migration-managed schema" as the success criteria: versioned, rollback-capable schema driven by plain SQL migration files.
- The Implementer chooses stdlib `sqlite3` + plain SQL migration files through `migrations.runner.ensure_schema` (already wired into `batch.py` via `from migrations.runner import ensure_schema`) — not SQLAlchemy/Alembic or any heavy dependency.
- This satisfies ambition (versioned, rollback-capable schema, ordered migrations) and minimalism (stdlib only, no new deps, surgical use of existing `migrations/` tooling).

## 4. Enforcement

How this principle is enforced in the workflow:

- `EPIC_PLAN.md` must include an "Alternatives evaluated" section per task (already required by `be-ambitious`), documenting at least two approaches with constraints and failure modes.
- The Implementer must flag any task where minimalism conflicts with success criteria back to the Planner for re-scoping, rather than silently over-building or under-delivering.
- QA verifies both: spec met (ambition) AND no bloat/deadweight (minimalism) — confirming the scope was delivered and the implementation used stdlib-first, surgical, dependency-free code where possible.
