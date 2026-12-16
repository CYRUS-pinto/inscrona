# AGENTS_CONFIG.md

This file defines the configuration and source mapping for all autonomous agents in the Inscrona ecosystem.

## 1. Source Mapping Standards

To ensure consistency across the project, agents must refer to the following source artifacts:

| Category | Artifact Path | Purpose |
| :--- | :--- | :--- |
| **Design System** | `DESIGN.md` | UI/UX guidelines, tokens, and components (replaces voltagent/awesome-design-md). |
| **Editor Plugins** | `.cursor-plugin/` | Entrypoint for IDE extensions and automation (replaces cursor/plugins). |
| **Agent Skills** | `skills/*/SKILL.md` | Functional definitions and capabilities (replaces google-labs-code/stitch-skills). |
| **Prompt Engineering** | `prompts/awesome/*.md` | Specialized agent persona instructions (replaces ai-boost/awesome-prompts). |

## 2. Agent Configuration
- **Strategic Planner:** Configured to read `prompts/awesome/planning_prompt.md`, `DESIGN.md`, and `skills/` for decomposition tasks.
- **Tactical Implementer:** Configured to read `prompts/awesome/implementation_prompt.md`, `DESIGN.md`, and `skills/` for code generation.
- **QA Specialist:** Configured to read `prompts/awesome/qa_prompt.md` and `skills/` for verification tasks.

Agents MUST NOT duplicate rules contained within these artifacts.
