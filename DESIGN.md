# DESIGN.md

# Overview
Inscrona is a professional EdTech grading workstation. Our design language is **"Invisible SaaS"**—high-density, typography-driven interfaces that maximize teacher throughput while minimizing cognitive friction. We prioritize clarity, performance, and accessibility.

## Brand Standards
*   **Aesthetic:** Clean, professional, Google-Docs-inspired.
*   **Tone:** Trustworthy, precise, efficient, supportive.
*   **Accessibility:** WCAG AA compliant. Minimum 7:1 contrast for body text, 4.5:1 for UI elements. Focus states are mandatory.

## Design Tokens (Foundation)
Derived from `mobile/src/utils/theme.ts` & `templates/index.html`.

### Color Palette
| Purpose | Token | Hex |
| :--- | :--- | :--- |
| Brand | `--brand` | `#5645d4` |
| Primary Ink | `--ink` | `#101828` |
| Secondary Ink | `--ink-2` | `#344054` |
| Muted | `--muted` | `#667085` |
| Background | `--bg` | `#f4f5f7` |
| Surface | `--surface` | `#ffffff` |
| Success | `--success-ink` | `#067647` |
| Warning | `--warn-ink` | `#93370d` |
| Error | `--danger-ink` | `#b42318` |

### Typography
*   **UI:** Inter (400, 500, 600, 700, 800)
*   **Data/Monospaced:** JetBrains Mono (400, 500, 700)
*   **Scale:** Base 15px/1.55 line height.

### Layout & Spacing
*   **Rhythm:** 8px base grid.
*   **Radius:** `--radius-s: 8px`, `--radius-m: 10px`, `--radius-l: 14px`.
*   **Shadows:** `--shadow-1` (Subtle), `--shadow-2` (Depth).

## Component Specs

### Grading Upload (UI)
*   **Dropzone:** 2px dashed border, `--radius-m`, hover `var(--brand)`.
*   **Stages:** Step-by-step indicator showing progress, state (pending/active/done), and elapsed time (monospace).
*   **Buttons:** Min-height 48px (Primary), 44px (Ghost/Secondary).

### Confidence Badges
*   Use background-light (e.g., `--success-bg`) with dark-text (`--success-ink`) and subtle borders. High-contrast indicators for non-confident OCR results.

## Motion & Accessibility
*   **Motion:** `cubic-bezier(0.2, 0, 0, 1)`, duration 0.18s.
*   **A11y:** Focus-visible states are standard (2px brand outline). Skip-links included for accessibility.

## Do/Don't
*   **Do:** Use high-contrast color for errors; prioritize data clarity.
*   **Don't:** Import heavy UI libraries. No bloat. Stick to standard primitives.
