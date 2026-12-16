# docs/REPO_AUDIT.md

This document audits the integration of external best-practice reference repositories into the Inscrona project.

## 1. Source Adoption

| Source Reference | Adopted Artifacts | Adoption Status |
| :--- | :--- | :--- |
| `voltagent/awesome-design-md` | `DESIGN.md` | Adopted; provides core UI/UX guidelines and token system. |
| `cursor/plugins` | `.cursor-plugin/` | Adopted; provides standardized IDE automation. |
| `google-labs-code/stitch-skills` | `skills/*/SKILL.md` | Adopted; provides functional agent definitions. |
| `ai-boost/awesome-prompts` | `prompts/awesome/*.md` | Adopted; provides specialized agent persona instructions. |

## 2. Deliberate Omissions & Risks

- **UI Libraries:** While Tailwind is adopted, third-party component library *code* from external references was deliberately skipped. We use `Park UI` and `Magic UI` concept patterns locally to maintain the "unslop" constraint (no unnecessary dependencies).
- **Complexity Risk:** The staged batch pipeline (`batch.py`) is highly custom. Standardizing it via `skills/` is required to mitigate maintenance debt.
- **Drift Risk:** The mobile API (`mobile/`) drift from web routes (see `ARCHITECTURE.md` § Drift) is a critical technical debt item requiring immediate remediation through shared API contract validation.

## 3. Remaining Gaps

- **Auth Lifecycle:** Web routes currently lack token-gating (RISKS.md R3), whereas mobile routes enforce it. A unified authentication middleware layer is missing.
- **Inference Reliability:** `batch.py` relies on `sqlite3` manually; full transition to ORM or structured migration management is not yet implemented.
