# Research & Market Validation: Inscrona

```json
{
  "schemaVersion": 1,
  "documentType": "research",
  "appName": "Inscrona",
  "oneLiner": "Autonomous Handwritten Exam Evaluation & Speed-Grading Workstation",
  "targetUsers": "University Engineering Faculty and Evaluators",
  "mode": "guided",
  "status": "validated"
}
```

## 1. Market Analysis & Landscape

### Problem Definition
Engineering faculty evaluate 60 to 180 handwritten exam papers per section across core technical domains (Data Structures & Algorithms, Operating Systems, Computer Networks, Discrete Mathematics, Java/OOP). Evaluators spend 15–25 hours per exam cycle manually scoring, tallying, cross-verifying choice rules (e.g., "Best 6 of 7", "Any 5 of 8"), and entering marks into spreadsheets. 

### Existing Competitor Comparison
| Solution | Primary Focus | Limitations for Engineering Exams |
| :--- | :--- | :--- |
| **Gradescope (Turnitin)** | Digital bubble sheets & rubric-based manual grading | Expensive enterprise licensing, requires manual box-drawing, lacks local autonomous zero-credit OCR burst, rigid choice rule calculation. |
| **Crowdmark** | Collaborative online grading | Cloud-hosted with per-student SaaS fees; lacks automated ink-to-rubric bounding box pulse and offline local execution. |
| **Co-Grader / AI LMS Add-ons** | General text essays and LMS quiz scoring | Fails completely on handwritten C++/Java code, pointer diagrams, memory maps, and math derivations. |
| **Inscrona Advantage** | Autonomous local-first speed-grader with hybrid OCR, deterministic choice engine, and zero API expense. | Sub-second keyboard workstation, 100% mathematical integrity on choice rules, local SQLite data sovereignty, and interactive DevTools-verified UI. |

---

## 2. Technical Recommendations

### Architecture Overview
- **Local-First Core**: FastAPI backend serving lightweight ES2024 vanilla JavaScript frontend with zero bundler friction.
- **Data Persistence**: SQLite with Write-Ahead Logging (`PRAGMA journal_mode=WAL;`), ensuring atomic transactions and instant sub-10ms query times for 1,000+ papers.
- **Inference Pipeline**:
  - **Tier 1 (Fast Path)**: Local OpenCV document deskewing, contour-based bounding box segmentation, and local OCR.
  - **Tier 2 (Burst Mode)**: Free Google Colab Tesla T4 GPU tunnel for complex handwriting vision inference without incurring commercial cloud API costs.
- **Mathematical Choice Engine**:
  - Strictly derives total score and percentage from individual rubric question scores.
  - Supports deterministic rule sets (`All Compulsory`, `Best 6 of 7`, custom schemes).
  - Eliminates discrepancies between student scorecard cards and individual marks.

---

## 3. Tool & Stack Recommendations

| Component | Technology | Cost / Licensing | Rationale |
| :--- | :--- | :--- | :--- |
| **Backend** | Python 3.12+, FastAPI, Uvicorn | Free / Open Source (MIT) | Asynchronous I/O, auto-generated OpenAPI schemas, minimal memory footprint. |
| **Database** | SQLite3 (`database.db`) | Free / Public Domain | Single-file zero-config storage, embeddable, WAL-mode concurrency. |
| **Frontend** | Vanilla JS + HTML5 + CSS3 | Free | Zero build step, immediate hot-reload, long-term stability. |
| **Design System** | Notion Design System | Custom tokens | Symmetrical 8px/12px geometry, `#0a1530` navy header, `#5645d4` purple CTA, `#f6f5f4` surface. |
| **Local Worker** | OpenCode (`opencode run`) | Free / Open Source | Junior worker for repetitive tests, formatting, and file modifications. |
| **Browser QA** | Chrome DevTools MCP | Free | Headless and interactive DOM inspection, console auditing, and visual screenshot verification. |

---

## 4. MVP Feature Prioritization (MoSCoW)

### Must Have (P0)
- Autonomous answer sheet ingestion (PDF/JPG/PNG) and question block segmentation.
- Mathematical choice engine (`Best 6 of 7`, `All Compulsory`) with fractional summation and live percentage sync.
- Dual-pane Notion workstation: High-resolution student canvas on the left, rubric evaluation pane on the right.
- Question-to-Ink alignment: Clicking a rubric question automatically pans the canvas and triggers a purple glowing outline (`pulseGlow`) over the corresponding handwritten region.

### Should Have (P1)
- Speed-grader hotkeys (`J`/`K` navigation, `A` approve, `E` override, `P` print grade slip, `Esc` dismiss).
- Real-time classroom analytics ribbon: Total graded, class average, pass rate, and review alert indicators.
- Printable tamper-evident grade slip with student registration, question breakdown, and teacher signature line.
- CSV export for institutional LMS gradebook upload.

### Could Have (P2)
- Student review portal for verified score breakdown inspection.
- Confidence scoring flags for low-visibility handwriting.

### Out of Scope (v2+)
- Automated plagiarism cross-checking against internet repositories.
- Biometric exam hall identity verification.

---

## 5. Risk Assessment & Mitigations

| Risk | Severity | Mitigation |
| :--- | :--- | :--- |
| **OCR Misinterpretation on Cursive Handwriting** | High | Human-in-the-loop review queue: flag items with confidence < 0.70 for 1-click teacher override (`E` key). |
| **Choice Rule Calculation Inconsistency** | High | Centralized mathematical choice engine; all totals dynamically derived from `per_question_grades`. Zero manual tallying. |
| **Credit Exhaustion / High API Costs** | Medium | OpenCode employee protocol for mechanical development tasks; local OCR and free Colab T4 GPU for batch inference. |
| **Student Privacy & Data Compliance** | High | Local-first deployment on university premise; no student PII exported to public third-party SaaS databases. |

---

## 6. Cost Estimates

| Category | Development / MVP | Production at Scale |
| :--- | :--- | :--- |
| **Server & Hosting** | $0 (Local workstation / departmental PC) | $0 (Existing lab server or intranet host) |
| **Cloud GPU Burst** | $0 (Google Colab Free Tier / Tesla T4) | $10/mo (Colab Pro or self-hosted RTX GPU) |
| **AI Frontier API Credits** | $0 (Preserved via OpenCode junior worker & local models) | $0 (Deterministic rubric + free vision models) |
| **Total Operating Cost** | **$0 / month** | **<$10 / month** |

---

## 7. AI Safety, Privacy & Ownership

1. **Data Boundary**: Student exam papers contain sensitive academic records (grades, names, roll numbers). All student artifacts remain strictly within local storage (`uploads/`, `database.db`) or user-controlled GPU tunnels.
2. **Deterministic Evaluation**: Final marks are never generated by unconstrained probabilistic LLM outputs; marks are computed by deterministic arithmetic formulas over extracted rubric criteria.
3. **Audit Trail**: Every override and approval logs the timestamp and teacher action, creating a transparent, dispute-free grading history.

---

## 8. Next Steps

1. Maintain 100% compliance with `npx vibeworkflow doctor`.
2. Expand test suite coverage across edge cases in choice rules (`tests/test_teacher_tools.py`).
3. Conduct interactive visual verification of the teacher workstation UI using Chrome DevTools MCP.

---

## Handoff Context
<!-- Machine-readable summary for the next workflow step. Do not delete; the next prompt in the workflow reads this block. -->
- Stage: research
- App name: Inscrona
- User level: B
- Target platform: web
- Budget: Free / Open Source (Local + Colab GPU)
- Timeline: Semester 3 Midterm Examination Cycle
- AI in product scope: yes
- Source files: docs/research-Inscrona.md
