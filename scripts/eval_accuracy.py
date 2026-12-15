"""scripts/eval_accuracy.py — Lane A (100% local) OCR & grading accuracy harness.

Modes:
1. Offline audit of existing results/*_grade.json (default):
   uv run python scripts/eval_accuracy.py --results-dir results [--ground-truth gt.json] [--limit 10]
2. Live local Ollama evaluation on local images (burst=False, zero cloud calls):
   uv run python scripts/eval_accuracy.py --live-dir uploads --limit 5 [--ground-truth gt.json]

Metrics reported:
- OCR loop rate (fraction of papers where clean_duplicate_ocr_loops truncates runaway repeats)
- OCR quality gate failures (empty / boilerplate)
- Choice-rule math mismatches (stored total_marks != deterministic apply_choice_rule sum)
- Grading MAE vs teacher ground truth (when --ground-truth JSON {job_id_or_reg: expected_marks} provided)
- p50 processing latency (ms)
"""

import argparse
import asyncio
import base64
import json
import os
import statistics
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# Lane A hard boundary: never send local student-script exceptions/paths to Sentry
os.environ["SENTRY_DSN"] = ""

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import blocks
import main


def _evaluate_record(data: Dict[str, Any], ground_truth: Dict[str, float]) -> Dict[str, Any]:
    raw_ocr = str(data.get("ocr_text", "") or "")
    cleaned_ocr = blocks.clean_duplicate_ocr_loops(raw_ocr)
    loop_detected = bool(raw_ocr and len(raw_ocr) - len(cleaned_ocr) >= 60)
    quality = blocks.assess_ocr_quality(raw_ocr) if raw_ocr else {"ok": False, "reason": "empty"}

    q_grades = data.get("question_grades") or []
    math_mismatch = False
    if q_grades:
        reconciled = main.apply_choice_rule(
            q_grades,
            choice_rule=data.get("choice_rule"),
            fallback_total=float(data.get("total_marks", 0) or 0),
            fallback_max=float(data.get("max_total_marks", 10) or 10),
        )
        stored_total = float(data.get("total_marks", data.get("marks", 0)) or 0)
        if abs(stored_total - reconciled["total_marks"]) > 0.05:
            math_mismatch = True

    abs_err: Optional[float] = None
    jid = str(data.get("job_id", ""))
    reg = str(data.get("reg_no", "") or "")
    for key in (jid, reg):
        if key and key in ground_truth:
            stored_total = float(data.get("total_marks", data.get("marks", 0)) or 0)
            abs_err = abs(stored_total - float(ground_truth[key]))
            break

    return {
        "job_id": jid,
        "loop_detected": loop_detected,
        "ocr_ok": bool(quality["ok"]),
        "math_mismatch": math_mismatch,
        "latency_ms": float(data.get("processing_time_ms", 0) or 0),
        "abs_error": abs_err,
    }


def _load_ground_truth(path: Optional[str]) -> Dict[str, float]:
    if not path:
        return {}
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Ground truth file not found: {p}")
    raw = json.loads(p.read_text(encoding="utf-8"))
    return {str(k): float(v) for k, v in raw.items()}


async def _run_live(live_dir: Path, limit: int, rubric: str) -> List[Dict[str, Any]]:
    images = sorted(
        p for p in live_dir.iterdir()
        if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".heic", ".heif", ".webp"}
    )[:limit]
    records: List[Dict[str, Any]] = []
    for img_path in images:
        t0 = time.perf_counter()
        jpeg_bytes = main.normalize_image_to_jpeg(img_path.read_bytes(), max_edge=main.OCR_LONGEST_EDGE)
        b64 = base64.b64encode(jpeg_bytes).decode()
        out = await main._grade_with_fallback(
            image_b64=b64,
            rubric=rubric,
            job_id=f"eval_{img_path.stem[:16]}",
            burst=False,
        )
        reconciled = main.apply_choice_rule(
            out.get("question_grades") or [],
            choice_rule=out.get("choice_rule"),
            fallback_total=float(out.get("total_marks", 0) or 0),
            fallback_max=float(out.get("max_total_marks", 10) or 10),
        )
        out.update(reconciled)
        out["job_id"] = img_path.stem
        out["processing_time_ms"] = int((time.perf_counter() - t0) * 1000)
        records.append(out)
    return records


def main_cli() -> int:
    parser = argparse.ArgumentParser(description="Inscrona Lane A local accuracy evaluation harness")
    parser.add_argument("--results-dir", default="results", help="Directory of *_grade.json files for offline audit")
    parser.add_argument("--live-dir", default="", help="Optional directory of images for live local Ollama eval")
    parser.add_argument("--ground-truth", default="", help="Optional local JSON mapping job_id/reg_no -> teacher marks")
    parser.add_argument("--rubric", default="Grade out of 20 based on technical accuracy and completeness.")
    parser.add_argument("--limit", type=int, default=10, help="Max papers to evaluate")
    parser.add_argument("--strict", action="store_true", help="Exit 1 if loop_rate > 0 or math_mismatches > 0")
    args = parser.parse_args()

    gt = _load_ground_truth(args.ground_truth or None)
    if args.live_dir:
        records = asyncio.run(_run_live(Path(args.live_dir), args.limit, args.rubric))
    else:
        res_dir = Path(args.results_dir)
        files = sorted(res_dir.glob("*_grade.json"), key=lambda f: f.stat().st_mtime, reverse=True)[:args.limit]
        records = []
        for f in files:
            try:
                d = json.loads(f.read_text(encoding="utf-8"))
                d.setdefault("job_id", f.stem.replace("_grade", ""))
                records.append(d)
            except Exception:
                continue

    if not records:
        print(json.dumps({"evaluated": 0, "status": "no_records"}, indent=2))
        return 0

    evals = [_evaluate_record(r, gt) for r in records]
    n = len(evals)
    loops = sum(1 for e in evals if e["loop_detected"])
    ocr_fails = sum(1 for e in evals if not e["ocr_ok"])
    math_errs = sum(1 for e in evals if e["math_mismatch"])
    latencies = [e["latency_ms"] for e in evals if e["latency_ms"] > 0]
    errs = [e["abs_error"] for e in evals if e["abs_error"] is not None]

    summary = {
        "evaluated": n,
        "ocr_loop_count": loops,
        "ocr_loop_rate_pct": round(100.0 * loops / n, 1),
        "ocr_quality_fail_count": ocr_fails,
        "math_mismatch_count": math_errs,
        "p50_latency_ms": round(statistics.median(latencies), 1) if latencies else 0.0,
        "mae_vs_ground_truth": round(sum(errs) / len(errs), 2) if errs else None,
        "ground_truth_matched": len(errs),
    }
    print(json.dumps(summary, indent=2))
    if args.strict and (loops > 0 or math_errs > 0):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main_cli())
