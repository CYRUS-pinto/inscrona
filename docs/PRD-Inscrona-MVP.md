# Product Requirements Document: Inscrona MVP

```json
{
  "schemaVersion": 1,
  "documentType": "prd",
  "appName": "Inscrona",
  "oneLiner": "Autonomous Handwritten Exam Evaluation & Speed-Grading Workstation",
  "targetUsers": "University Engineering Faculty and Evaluators",
  "mustHave": [
    "Autonomous Paper Ingestion & OCR",
    "Mathematical Choice Engine",
    "Interactive Teacher Workstation",
    "Question-to-Ink Synchronizer",
    "Speed-Grader Hotkeys"
  ],
  "notInMvp": [
    "Automated plagiarism cross-checking against web repositories",
    "Biometric facial verification"
  ]
}
```

## Product Overview

**App Name:** Inscrona
**Tagline:** Autonomous Handwritten Exam Evaluation & Speed-Grading Workstation
**Launch Goal:** Grade 100+ handwritten student exam scripts in minutes with zero mathematical discrepancies, instant ink-to-rubric inspection, and one-click verified grade slips.
**Target Launch:** Production Ready (Semester 3 Midterm Examination Cycle)

## Who It's For

### Primary User: Dr. Preethi & Faculty Evaluators
Engineering professors and teaching assistants grading 60 to 180 handwritten exam papers per section across Data Structures & Algorithms, Operating Systems, Computer Networks, and Mathematics.

**Their Current Pain:**
- Evaluators spend 15-25 hours manually scoring, summing, and reconciling multi-question papers.
- Choice rules ("Answer any 5 out of 7 questions") cause math errors, student disputes, and re-evaluation requests.
- Clunky LMS interfaces force teachers to click back and forth between question schemes, student scans, and spreadsheets.

**What They Need:**
- Rapid keyboard-driven speed grading (`J`/`K` navigation, `A` approve, `E` override, `P` slip).
- Exact question-to-ink alignment (click a rubric score, canvas scrolls directly to the student's physical ink).
- Transparent math logic (e.g. Best 6 of 7 vs All Compulsory) automatically evaluated with zero calculation errors.

### Secondary User: Engineering Student
Students reviewing their graded answer sheets to understand where marks were awarded or deducted.

**Their Current Pain:**
- Students only receive a final number with no visibility into per-question feedback.
- Long administrative delays when requesting re-evaluation or mark verification.

**What They Need:**
- Clear, tamper-evident Grade Slip showing question-wise breakdown, confidence scores, and marker feedback.

## The Problem We're Solving

Handwritten exam grading in universities is one of the most error-prone and time-consuming bottlenecks in higher education. Faculty members are overwhelmed by repetitive scanning and manual summing, leading to grading fatigue, math discrepancies, and delayed grade distributions. Inscrona provides an end-to-end autonomous evaluation pipeline that combines local OCR segmentation with vision-based inference, strict rubric choice rules, and speed-grading ergonomics.

**Why Existing Solutions Fall Short:**
- Generic AI chatbots hallucinate grades without grounding them in the student's actual handwritten ink.
- Traditional LMS quiz modules only work for digital multiple-choice, not paper-and-ink engineering exams with code, trees, and math proofs.
- Existing OCR tools fail on cursive handwriting, variable layout bounding boxes, and complex multi-part optional questions.

## Core Features (MVP)

| Feature | Description | Priority |
| :--- | :--- | :--- |
| **Autonomous Paper Ingestion & OCR** | Ingest handwritten PDF/JPG/PNG answer papers, extract bounding boxes, detect question blocks, and run local OCR / Colab GPU burst. | P0 |
| **Mathematical Choice Engine** | Evaluate rules ("Best 6 of 7", "All Compulsory", "Custom Selection") with exact fractional summation and percentage sync. | P0 |
| **Interactive Teacher Workstation** | Notion-style workstation (`#0a1530` topbar, `#5645d4` accent, `#f6f5f4` surface) with dual-pane layout: Student Canvas + Marks Rubric. | P0 |
| **Question-to-Ink Synchronizer** | Clicking any rubric question automatically pans the canvas and pulses the student's handwritten response with purple glow. | P0 |
| **Speed-Grader Hotkeys** | Full keyboard control: `[→]`/`[J]` next, `[←]`/`[K]` prev, `[A]` approve/verify, `[E]` override marks, `[P]` print slip. | P1 |
| **Classroom Analytics Ribbon** | Real-time aggregate telemetry: Total Graded, Class Average, Pass Rate, Review Queue count, and CSV Export. | P1 |
| **Tamper-Evident Grade Slip** | Printable modal with student registration number, question-by-question marks, teacher feedback, and verification badge. | P1 |
| **Student Review Portal** | Dedicated inspect view allowing students to review rubric criteria, marks lost, and request faculty re-evaluation. | P2 |

## Out of Scope (Not in MVP)

- Automated plagiarism cross-checking against internet repositories (planned for v2).
- Biometric facial verification of students during exam hall scanning.
- Direct LMS grade synchronization via LTI 1.3 protocol (exports via CSV in MVP).

## Handoff Context

- **App Name:** Inscrona
- **Technical Level:** Developer / AI Agent Co-pilot
- **Platform:** Web Application (FastAPI + Modern HTML5/CSS3/Vanilla JS + SQLite + Vision/OCR Pipeline)
- **Budget:** Open source & local GPU acceleration, Colab T4 burst option
- **Timeline:** Current Academic Semester
- **Mode:** Guided Vibe-Coding Workflow
- **Constraints:** Zero mathematical errors, sub-second keyboard interactions, Notion design system compliance
- **Decisions:** Integrated local FastAPI backend with SQLite storage, Notion design system tokens, Chrome DevTools verification loop
- **Open Questions:** None
