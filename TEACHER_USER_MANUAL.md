# Inscrona — Faculty User Manual & Deployment Guide

> **Inscrona** is an AI-augmented examination evaluation and audit platform designed specifically for university faculty, evaluators, and exam boards. It reads handwritten student answer papers, maps answers to question schemas, evaluates content against rigorous rubrics, and maintains complete faculty override authority.

---

## 🚀 1. One-Click Launch (Zero Technical Setup)

1. **Start the Workstation:**
   - On Windows: Double-click **`run_teacher_workstation.bat`** in the application folder.
   - The server will boot automatically, and your default web browser will open straight to:  
     👉 **`http://localhost:8000/`**
2. **Hardware Adaptive Engine:**
   - **Local Mode:** If your machine has a dedicated GPU or local Ollama installed, Inscrona operates 100% offline with zero external network dependencies.
   - **Cloud GPU Burst (Tesla T4):** For laptops without high-end GPUs, Inscrona connects automatically to the free Google Colab burst worker for instant **3-second** OCR and grading turnaround.

---

## 📝 2. Grading a Single Exam Paper

1. Navigate to the **Grade a Paper** tab in the center workspace.
2. Select **Single Paper**.
3. **Upload Answer Sheet:**
   - Drag and drop an answer sheet photo or scan (`JPG`, `PNG`, `HEIC`, `PDF`).
   - Photos taken on smartphones are automatically oriented, contrast-adjusted, and resized to prevent model memory overload.
4. **Master Question Paper & Marking Scheme (Optional):**
   - Click **Upload Master Question Paper** to attach the official exam question paper.
   - Or paste/type your rubric in the **Rubric / Marking Scheme** box (e.g. `Part A: Q1 (2m), Q2 (2m)... Part B: Q6 (10m)...`).
   - Quick presets available: `Short answers`, `Essay`, `Maths / proof`.
5. Click **⚡ Grade Answer Paper**:
   - The Datalab split-canvas workstation will load the student paper side-by-side with recognized handwriting blocks, bounding boxes, score donut, per-question marks, and feedback.

---

## 📁 3. Bulk Grading an Entire Class Batch

1. Click **📁 Batch Grading (Class)** in the workspace tab bar.
2. Select or drag 10 to 80 student answer sheets simultaneously.
3. Select your desired engine:
   - `Auto-Adaptive` (Default — balances speed and local VRAM safety).
   - `Colab T4 Burst` (Fastest — offloads batch to cloud GPU).
   - `Staged Local` (100% offline — transcribes all handwriting first, then grades, preventing VRAM thrashing on consumer hardware).
4. Click **Start Batch Grading**:
   - A real-time dual-phase progress bar tracks transcription and evaluation progress across the entire class.
   - Results populate dynamically in the **Papers Queue** on the left.

---

## ✏️ 4. Faculty Manual Override & Mark Adjustments

Faculty retain ultimate academic authority over all marks:

1. When viewing any graded paper in the **Result & Workstation** pane, locate the **Edit / Override** button in the score summary.
2. Click **✏️ Edit / Override**:
   - Adjust individual question marks (e.g. adjust Q1 from 3.5 to 5.0).
   - Correct or assign the Student Registration Number / USN (e.g. `1MS22CS045`) or Student Name.
   - Update evaluator notes and feedback comments.
3. Click **Save Override**:
   - Changes are saved immediately to disk and database.
   - Total marks, percentage, and letter grades are recalculated dynamically with strict bounds clamping (0–100%).

---

## 🖨️ 5. Printing Official Student Grade Slips

1. In the score header, click **🖨️ Print Grade Slip**.
2. A formal academic grade sheet will open in a new tab:
   - Includes Student USN, Candidate Name, Evaluation Date, and Reference Job ID.
   - Formatted question-wise mark table with marks awarded, maximum marks, and feedback.
   - Overall score, percentage, and letter grade banner.
   - Evaluator signature line and institutional department seal section.
3. Click **Print / Save as PDF** or press `Ctrl + P` to generate printouts for students or department records.

---

## 📊 6. Exporting to University Portals & Excel

1. At the top right of the application bar, click **Export CSV**.
2. Downloads `university_grade_sheet.csv` pre-formatted for direct import into university portals, Google Sheets, or Microsoft Excel:
   - Columns: `Registration_No`, `Student_Name`, `Job_ID`, `Total_Marks`, `Max_Marks`, `Percentage`, `Letter_Grade`, `Confidence`, `Model_Used`, `Graded_At`, `Feedback`.

---

## ☁️ 7. Setting Up the Free Google Colab GPU Burst (Optional)

If grading large exam batches on a lightweight faculty laptop:

1. Open `Inscrona_Colab_Remote_Inference.ipynb` in [Google Colab](https://colab.research.google.com).
2. Set Runtime to **GPU** (`Tesla T4`).
3. Run the notebook cell:
   - Installs `glm-ocr` and `llama3.2:3b` in the cloud container.
   - Starts Cloudflare/Pinggy tunnel and prints the public URL (e.g. `https://xxxx.trycloudflare.com`).
4. Paste the URL into your local `.env`:
   ```env
   COLAB_INFERENCE_URL=https://xxxx.trycloudflare.com
   ```
5. Restart `run_teacher_workstation.bat`. The UI will display **`⚡ Cloud Burst (Tesla T4)`**, delivering sub-4-second grading turnaround.

---

## 🐳 8. College IT / Docker Deployment

For institutional server deployments on Linux or Windows Server:

```bash
# Clone and enter directory
cd Inscrona

# Boot containerized stack with auto-restart
docker compose up -d

# Verify health
curl http://localhost:8000/health
```

The server binds to port `8000` with automated health checks, persistent SQLite volume mapping (`database.db`), and isolated storage volumes for `uploads/` and `results/`.
