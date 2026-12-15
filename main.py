"""Inscrona FastAPI backend — sequential OCR + grading pipeline."""
import base64
import csv
import html
import io
import json
import os
import re
import time
import uuid
import secrets
import asyncio
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, Set, Optional, List, Any

try:
    import pillow_heif
except ImportError:
    pillow_heif = None
import requests
import httpx
import sentry_sdk
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile, WebSocket, WebSocketDisconnect, Depends
from fastapi.responses import FileResponse, HTMLResponse, StreamingResponse, JSONResponse, Response
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from loguru import logger
from pydantic import BaseModel, Field, field_validator
from pydantic.types import PositiveInt
from batch import StagedBatchManager
from cloud_api import cloud_grade, is_cloud_api_available
from blocks import (
    extract_document_blocks,
    extract_student_identity,
    clean_duplicate_ocr_loops,
    assess_ocr_quality,
    check_image_quality,
    detect_exam_set,
    order_pages_by_ocr,
    check_roll_number_mismatch,
)
from hardware import detect_hardware, get_recommended_settings
from db_audit import (
    init_audit_db,
    backfill_legacy_papers,
    record_audit_log,
    get_audit_history,
    verify_audit_chain,
    get_paper_pages,
    register_paper_page,
    compute_grade_slip_sha256,
)
from local_ocr import probe_local_models, run_local_ocr_extraction
from booklet_service import process_booklet_images, process_booklet_pdf
import templates_service


def _load_dotenv(path: str = ".env") -> None:
    """Minimal .env loader (stdlib only — no new dependencies per CONSTRAINTS.md).

    Parses KEY=VALUE lines, ignores blanks and #-comments, strips matching
    quotes. Never overrides variables already present in the environment.
    """
    try:
        text = Path(path).read_text(encoding="utf-8").lstrip("\ufeff")
    except OSError:
        return
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip()
        if not key or key in os.environ:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ[key] = value


_load_dotenv()

# ---------------------------------------------------------------------------
# Sentry initialization (opt-in via SENTRY_DSN env var; default OFF, no PII)
# ---------------------------------------------------------------------------
SENTRY_DSN = os.getenv("SENTRY_DSN", "").strip()
if SENTRY_DSN:
    try:
        sentry_sdk.init(
            dsn=SENTRY_DSN,
            send_default_pii=False,
            traces_sample_rate=0.1,
            profiles_sample_rate=0.1,
            environment=os.getenv("ENVIRONMENT", "development"),
        )
    except TypeError:
        sentry_sdk.init(
            dsn=SENTRY_DSN,
            traces_sample_rate=0.1,
            environment=os.getenv("ENVIRONMENT", "development"),
        )
    logger.info("Sentry initialized (PII disabled)")

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------
OLLAMA_URL = "http://127.0.0.1:11434"
DB_PATH = "database.db"
UPLOAD_DIR = Path("./uploads")
RESULT_DIR = Path("./results")
JOB_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _validate_job_id(job_id: str) -> str:
    """Reject path-traversal or malformed job_ids."""
    if not job_id or not JOB_ID_RE.match(job_id):
        raise HTTPException(status_code=400, detail="Invalid job_id format")
    return job_id


def _safe_path(base_dir: Path, candidate: Path) -> Path:
    """Ensure candidate resolves strictly inside base_dir."""
    base_resolved = base_dir.resolve()
    cand_resolved = candidate.resolve()
    if not cand_resolved.is_relative_to(base_resolved):
        raise HTTPException(status_code=400, detail="Invalid file path")
    return cand_resolved
def _regrade_single_question_sync(ocr_text: str, question_id: str, updated_rubric: str, max_marks: float) -> Dict[str, Any]:
    prompt = f"""You are an expert academic grader. Regrade the question '{question_id}' (max marks: {max_marks}) based on the updated rubric:
{updated_rubric}

Student answer OCR text:
{ocr_text}

Return JSON: {{"marks_awarded": float, "confidence": float, "feedback": str}}
"""
    grade_raw = _ollama_generate(LOCAL_GRADING_MODEL, prompt, keep_alive=0, format_json=True, num_ctx=4096, num_predict=512)
    res = repair_json_string(grade_raw)
    
    marks = float(res.get("marks_awarded", 0.0))
    conf = float(res.get("confidence", 0.5))
    feedback = str(res.get("feedback", ""))
    
    return {
        "marks_awarded": max(0.0, min(float(max_marks), marks)),
        "confidence": max(0.0, min(1.0, conf)),
        "feedback": feedback
    }



def _safe_csv_cell(value: Any) -> Any:
    """Neutralize spreadsheet formula injection in CSV string cells."""
    if not isinstance(value, str):
        return value
    stripped = value.lstrip(" ")
    if stripped and stripped[0] in CSV_FORMULA_PREFIXES:
        return "'" + value
    return value


def _safe_content_disposition_filename(name: str) -> str:
    """Sanitize a filename for Content-Disposition headers."""
    safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
    return safe or "export"


def repair_json_string(cleaned: str) -> dict:
    """Parse LLM JSON output with standard-library repair for common syntax defects."""
    text = cleaned.strip()
    if text.startswith("```"):
        text = "\n".join([line for line in text.split("\n") if not line.startswith("```")])
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        repaired = text
        repaired = re.sub(r'("[^"\n]*")\s*\n\s*("([a-zA-Z0-9_]+)"\s*:)', r'\1,\n\2', repaired)
        repaired = re.sub(r'([\d\.]+|true|false)\s*\n\s*("[\w_]+"\s*:)', r'\1,\n\2', repaired)
        repaired = re.sub(r'(\}\s*)\n(\s*\{)', r'\1,\n\2', repaired)
        repaired = re.sub(r',\s*([\}\]])', r'\1', repaired)
        open_braces = repaired.count('{') - repaired.count('}')
        open_brackets = repaired.count('[') - repaired.count(']')
        if open_brackets > 0:
            repaired += ']' * open_brackets
        if open_braces > 0:
            repaired += '}' * open_braces
        parsed = json.loads(repaired)
    if not isinstance(parsed, dict):
        raise ValueError("Repaired JSON is not an object")
    return parsed
MAX_LONGEST_EDGE = 2000
# OCR tuning knobs (Phase 1 Task 3 — measured, see PROGRESS.md sweep table).
# Narrower edge / lower JPEG quality cut vision tokens (faster); the terse
# prompt cuts prompt tokens. Adopt a combo only via the eval-delta gate.
OCR_LONGEST_EDGE = int(os.getenv("OCR_LONGEST_EDGE", "1024"))
OCR_JPEG_QUALITY = int(os.getenv("OCR_JPEG_QUALITY", "90"))
OCR_PROMPT_TERSE = True
OCR_STOP_SEQUENCES = ["```\n```", "\n\n\n\n", "```\n\n```", "<|endoftext|>"]
GRADE_NUM_PREDICT = 2048
LOCAL_GRADING_MODEL = os.getenv("LOCAL_GRADING_MODEL", "llama3.2:3b")
LOCAL_OCR_MODEL = os.getenv("LOCAL_OCR_MODEL", "glm-ocr")

UPLOAD_DIR.mkdir(exist_ok=True)
RESULT_DIR.mkdir(exist_ok=True)

# Register HEIC opener with Pillow
if pillow_heif:
    pillow_heif.register_heif_opener()

from PIL import Image  # noqa: E402  (must come after heif registration)


def normalize_image_to_jpeg(
    raw_bytes: bytes,
    dest_path: Optional[Path] = None,
    max_edge: int = OCR_LONGEST_EDGE,
    quality: int = OCR_JPEG_QUALITY,
) -> bytes:
    """Validate image bytes, convert any mode (e.g. RGBA/P/HEIC) to RGB,
    resize longest edge <= max_edge (prevents GLM-OCR >2300px silent crash),
    and encode as JPEG. Optionally writes to dest_path."""
    img = Image.open(io.BytesIO(raw_bytes))
    img.verify()
    img = Image.open(io.BytesIO(raw_bytes))
    if img.mode != "RGB":
        img = img.convert("RGB")
    w, h = img.size
    if max(w, h) > max_edge:
        scale = max_edge / max(w, h)
        img = img.resize((max(1, int(w * scale)), max(1, int(h * scale))), Image.LANCZOS)
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=quality, optimize=True)
    jpeg_bytes = buf.getvalue()
    if dest_path is not None:
        dest_path.write_bytes(jpeg_bytes)
    return jpeg_bytes


_BEST_N_OF_M_RE = re.compile(r"best[_\s-]+(\d+)[_\s-]+of[_\s-]+(\d+)", re.I)


def classify_confidence(conf: float) -> Dict[str, Any]:
    """Calibrated 3-tier confidence bands (>=0.85 high, 0.70-0.84 medium/review, <0.70 low/hard-flag)."""
    c = min(1.0, max(0.0, float(conf or 0.0)))
    if c >= 0.85:
        return {
            "confidence": round(c, 3),
            "confidence_level": "high",
            "needs_review": False,
            "auto_accept_eligible": True,
            "flags": [],
        }
    if c >= 0.70:
        return {
            "confidence": round(c, 3),
            "confidence_level": "medium",
            "needs_review": True,
            "auto_accept_eligible": False,
            "flags": ["needs_review"],
        }
    return {
        "confidence": round(c, 3),
        "confidence_level": "low",
        "needs_review": True,
        "auto_accept_eligible": False,
        "flags": ["needs_review", "low_confidence"],
    }


def apply_choice_rule(
    question_grades: List[Dict[str, Any]],
    choice_rule: Optional[str] = None,
    fallback_total: float = 0.0,
    fallback_max: float = 10.0,
    expected_questions: Optional[int] = None,
    default_q_max: float = 10.0,
) -> Dict[str, Any]:
    """Deterministically derive total_marks, max_total_marks, percentage, and
    optional-question flags from question_grades + academic choice_rule.
    Supports both over-attempt (M > N best-N) and under-attempt (M < N zeroing)."""
    if not question_grades and not expected_questions:
        tot = max(0.0, float(fallback_total or 0.0))
        mx = max(0.0, float(fallback_max or 10.0))
        pct = min(100.0, max(0.0, round(100.0 * tot / mx, 1))) if mx > 0 else 0.0
        return {
            "question_grades": [],
            "total_marks": round(tot, 2),
            "max_total_marks": round(mx, 2),
            "percentage": pct,
            "choice_rule": choice_rule or "all_compulsory",
            "choice_options": None,
        }

    items = [dict(q) for q in question_grades]
    for q in items:
        q["marks_awarded"] = max(0.0, float(q.get("marks_awarded", q.get("marks", 0)) or 0))
        q["max_marks"] = max(0.01, float(q.get("max_marks", default_q_max) or default_q_max))
        q["is_optional"] = False

    rule_str = (choice_rule or "all_compulsory").strip().lower()
    m = _BEST_N_OF_M_RE.search(rule_str)
    required_n = expected_questions
    if not required_n and m:
        required_n = int(m.group(1))

    # Under-attempt (M < N): insert explicit 0.0 NOT_ATTEMPTED rows so max_total_marks is never shrunk
    if required_n and len(items) < required_n:
        per_q_max = float(items[0].get("max_marks", default_q_max) or default_q_max) if items else float(default_q_max)
        existing_ids = {str(q.get("question_id", "")).upper() for q in items}
        next_num = 1
        while len(items) < required_n:
            cand = f"Q{next_num}"
            next_num += 1
            if cand in existing_ids:
                continue
            existing_ids.add(cand)
            items.append({
                "question_id": cand,
                "question_text": "",
                "marks_awarded": 0.0,
                "max_marks": max(0.01, per_q_max),
                "confidence": 1.0,
                "feedback": "Not attempted (missing question)",
                "criterion_scores": {},
                "is_optional": False,
            })
    n_count = len(items)
    if m:
        keep_n = max(1, min(int(m.group(1)), len(items)))
        n_count = keep_n
        ranked_idx = sorted(
            range(len(items)),
            key=lambda i: (items[i]["marks_awarded"], items[i]["max_marks"]),
            reverse=True,
        )
        counted = set(ranked_idx[:keep_n])
        for idx, q in enumerate(items):
            q["is_optional"] = idx not in counted
        counted_items = [items[i] for i in range(len(items)) if i in counted]
        canonical_rule = f"best_{keep_n}_of_{int(m.group(2))}"
    else:
        counted_items = items
        canonical_rule = "all_compulsory"

    total_m = round(sum(q["marks_awarded"] for q in counted_items), 2)
    max_m = round(sum(q["max_marks"] for q in counted_items), 2)
    pct = min(100.0, max(0.0, round(100.0 * total_m / max_m, 1))) if max_m > 0 else 0.0
    choice_options = {
        "rule": canonical_rule,
        "counted_questions": n_count,
        "total_questions": len(items),
        "optional_qids": [q.get("question_id") for q in items if q.get("is_optional")],
    }
    return {
        "question_grades": items,
        "total_marks": total_m,
        "max_total_marks": max_m,
        "percentage": pct,
        "choice_rule": canonical_rule,
        "choice_options": choice_options,
    }

# ---------------------------------------------------------------------------
# Pairing & Auth
# ---------------------------------------------------------------------------

PAIRING_TOKENS: Dict[str, dict] = {}  # token -> {url, expires, created}
ACTIVE_WS: Dict[str, Set[WebSocket]] = {}  # job_id -> {websockets}

security = HTTPBearer(auto_error=False)


def _is_valid_token(token: Optional[str]) -> bool:
    """Validate token against INSCRONA_API_TOKEN (constant-time) or active PAIRING_TOKENS."""
    if not token:
        return False
    env_token = os.getenv("INSCRONA_API_TOKEN", "").strip()
    if env_token and secrets.compare_digest(token, env_token):
        return True
    entry = PAIRING_TOKENS.get(token)
    if entry is not None:
        if datetime.now() > entry["expires"]:
            PAIRING_TOKENS.pop(token, None)
            return False
        return True
    return False


def verify_token(credentials: HTTPAuthorizationCredentials = Depends(security)) -> str:
    if not credentials or credentials.scheme.lower() != "bearer":
        raise HTTPException(status_code=401, detail="Invalid authentication")
    token = credentials.credentials
    if not _is_valid_token(token):
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return token


def require_workstation_auth(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(security),
) -> Optional[str]:
    """Enforce single-faculty bearer auth when INSCRONA_API_TOKEN is configured.
    Accepts Authorization: Bearer <token> or ?token=<token> (for <img>/report/CSV downloads)."""
    env_token = os.getenv("INSCRONA_API_TOKEN", "").strip()
    if not env_token:
        return None
    token: Optional[str] = None
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    if not token:
        token = request.query_params.get("token")
    if not _is_valid_token(token):
        raise HTTPException(status_code=401, detail="Invalid or missing authentication token")
    return token


async def ws_auth(websocket: WebSocket, token: str) -> str:
    if not _is_valid_token(token):
        await websocket.close(code=4001, reason="Invalid or expired token")
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return token

# ---------------------------------------------------------------------------
# Pydantic schemas with validation
# ---------------------------------------------------------------------------

class RubricCriteria(BaseModel):
    """Individual grading criterion."""
    name: str = Field(..., min_length=1, max_length=100)
    weight: float = Field(..., ge=0.0, le=1.0)
    description: str = Field(default="", max_length=500)
    max_marks: PositiveInt = Field(default=10)

class GradingRubric(BaseModel):
    """Structured grading rubric."""
    criteria: List[RubricCriteria] = Field(default_factory=list)
    overall_instruction: str = Field(
        default="Rate the answer on a scale of 0-10 for content accuracy, completeness, and clarity.",
        max_length=2000
    )
    pass_threshold: float = Field(default=0.4, ge=0.0, le=1.0)
    
    @field_validator('criteria')
    @classmethod
    def validate_weights(cls, v):
        if v:
            total = sum(c.weight for c in v)
            if abs(total - 1.0) > 0.01:
                raise ValueError(f"Criteria weights must sum to 1.0, got {total}")
        return v

class QuestionGrade(BaseModel):
    """Grade for a single question."""
    question_id: str = Field(..., min_length=1)
    question_text: str = Field(default="", max_length=2000)
    marks_awarded: float = Field(..., ge=0)
    max_marks: float = Field(..., gt=0)
    confidence: float = Field(..., ge=0.0, le=1.0)
    feedback: str = Field(default="", max_length=1000)
    criterion_scores: Dict[str, float] = Field(default_factory=dict)
    section: Optional[str] = Field(default=None)
    part: Optional[str] = Field(default=None)
    is_optional: Optional[bool] = Field(default=False)

class GradeResult(BaseModel):
    """Complete grading result."""
    job_id: str = Field(..., min_length=1)
    total_marks: float = Field(..., ge=0)
    max_total_marks: float = Field(..., gt=0)
    percentage: float = Field(..., ge=0.0, le=100.0)
    overall_confidence: float = Field(..., ge=0.0, le=1.0)
    confidence_level: str = Field(..., pattern="^(high|medium|low)$")
    feedback: str = Field(default="", max_length=2000)
    question_grades: List[QuestionGrade] = Field(default_factory=list)
    ocr_text: str = Field(default="", max_length=50000)
    blocks: List[Dict[str, Any]] = Field(default_factory=list)
    processing_time_ms: int = Field(default=0, ge=0)
    model_used: str = Field(default="", max_length=50)
    fallback_used: bool = Field(default=False)
    flags: List[str] = Field(default_factory=list)
    reg_no: Optional[str] = Field(default=None)
    student_name: Optional[str] = Field(default=None)
    choice_rule: Optional[str] = Field(default=None)
    choice_options: Optional[Dict[str, Any]] = Field(default=None)
    created_at: datetime = Field(default_factory=datetime.utcnow)
    
    @property
    def is_pass(self) -> bool:
        return self.percentage >= 40.0
    
    @property
    def letter_grade(self) -> str:
        p = self.percentage
        if p >= 90: return "A+"
        elif p >= 80: return "A"
        elif p >= 70: return "B+"
        elif p >= 60: return "B"
        elif p >= 50: return "C"
        elif p >= 40: return "D"
        else: return "F"

class GradeRequest(BaseModel):
    """Request model for grading."""
    rubric: str = Field(default="Rate the answer on a scale of 0-10 for content accuracy, completeness, and clarity.", max_length=2000)
    structured_rubric: Optional[GradingRubric] = None
    return_ocr: bool = Field(default=True)
    return_question_breakdown: bool = Field(default=False)

class GradeOverrideRequest(BaseModel):
    """Teacher manual override and mark adjustments schema."""
    total_marks: Optional[float] = None
    max_total_marks: Optional[float] = None
    percentage: Optional[float] = None
    feedback: Optional[str] = None
    reg_no: Optional[str] = None
    student_name: Optional[str] = None
    question_grades: Optional[List[Dict[str, Any]]] = None
class RegradeQuestionRequest(BaseModel):
    question_id: str = Field(..., min_length=1, max_length=32)
    updated_rubric: str = Field(..., min_length=1, max_length=20000)
    job_ids: Optional[List[str]] = None

    @field_validator("question_id", "updated_rubric")
    @classmethod
    def must_not_be_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Must not be blank")
        return v.strip()

# ---------------------------------------------------------------------------
# FastAPI app
# ---------------------------------------------------------------------------

app = FastAPI(title="Inscrona", version="0.1.0")
batch_mgr = StagedBatchManager(db_path=DB_PATH)

# Initialize multi-page paper registry and tamper-evident audit ledger
try:
    init_audit_db(DB_PATH)
    backfill_legacy_papers(results_dir=str(RESULT_DIR), uploads_dir=str(UPLOAD_DIR), db_path=DB_PATH)
except Exception as _audit_init_err:
    logger.warning(f"Audit DB initialization / backfill: {_audit_init_err}")




@app.get("/hardware", dependencies=[Depends(require_workstation_auth)])
def get_hardware_info():
    return {
        "hardware": detect_hardware(),
        "recommended": get_recommended_settings()
    }

@app.get("/health")
def health():
    return {
        "status": "ok",
        "mode": _current_mode(),
        "colab_circuit_open": _colab_breaker["state"] == "OPEN",
        "cloud_api_available": is_cloud_api_available(),
        "hardware": detect_hardware(),
    }


@app.get("/")
def index():
    return FileResponse(Path("templates/index.html"), media_type="text/html")


@app.get("/manifest.json")
def pwa_manifest():
    return FileResponse(Path("static/manifest.json"), media_type="application/manifest+json")


@app.get("/sw.js")
def pwa_service_worker():
    return FileResponse(
        Path("static/sw.js"),
        media_type="application/javascript",
        headers={"Service-Worker-Allowed": "/"},
    )


@app.get("/icon.svg")
def pwa_icon():
    return FileResponse(Path("static/icon.svg"), media_type="image/svg+xml")


@app.get("/results", dependencies=[Depends(require_workstation_auth)])
def list_results():
    """Return a deduplicated list of all graded jobs with summary info."""
    results = []
    for p in sorted(RESULT_DIR.glob("*_grade.json"), key=lambda f: f.stat().st_mtime, reverse=True):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            stem = p.stem.replace("_grade", "")
            jid = data.get("job_id", stem)
            # Skip legacy reg_no alias copies if canonical job file exists
            if jid != stem and (RESULT_DIR / f"{jid}_grade.json").exists():
                continue
            job_id = stem
            ocr_prev = data.get("ocr_text", "")
            ident = extract_student_identity(ocr_prev) if ocr_prev else {}
            reg_num = data.get("reg_no") or ident.get("reg_no")
            st_name = data.get("student_name") or ident.get("student_name")
            total_m = float(data.get("total_marks", data.get("marks", 0)) or 0)
            max_m = float(data.get("max_total_marks", data.get("max_marks", 10)) or 10)
            pct = data.get("percentage")
            if pct is None:
                pct = round(100.0 * total_m / max_m, 1) if max_m > 0 else 0.0
            results.append({
                "job_id": job_id,
                "reg_no": reg_num,
                "student_name": st_name,
                "marks": total_m,
                "confidence": data.get("overall_confidence", data.get("confidence", 0)),
                "total_marks": total_m,
                "max_total_marks": max_m,
                "percentage": float(pct),
                "overall_confidence": data.get("overall_confidence", data.get("confidence", 0)),
                "feedback": data.get("feedback", ""),
                "timestamp": p.stat().st_mtime,
            })
        except Exception:
            continue
    return {"results": results}


@app.get("/results/export.csv", dependencies=[Depends(require_workstation_auth)])
def export_csv():
    """Stream a university-ready CSV of all grading results with Reg No, student name, and breakdown."""
    def generate():
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "reg_no", "student_name", "job_id", "total_marks", 
            "max_total_marks", "percentage", "letter_grade", 
            "confidence", "model_used", "graded_at", "feedback"
        ])
        yield buf.getvalue()
        buf.seek(0)
        buf.truncate(0)

        for p in sorted(RESULT_DIR.glob("*_grade.json"), key=lambda f: f.stat().st_mtime, reverse=True):
            stem = p.stem.replace("_grade", "")
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                jid = data.get("job_id", stem)
                # Avoid duplicate rows if an alias file exists with matching job_id
                if jid != stem and (RESULT_DIR / f"{jid}_grade.json").exists():
                    continue

                total_m = float(data.get("total_marks", data.get("marks", 0)) or 0)
                max_m = float(data.get("max_total_marks", 10) or 10)
                pct = float(data.get("percentage", 0) or 0)
                if pct == 0 and max_m > 0:
                    pct = round(100.0 * total_m / max_m, 1)

                letter = "F"
                if pct >= 90: letter = "A+"
                elif pct >= 80: letter = "A"
                elif pct >= 70: letter = "B+"
                elif pct >= 60: letter = "B"
                elif pct >= 50: letter = "C"
                elif pct >= 40: letter = "D"

                ocr_prev = data.get("ocr_text", "")
                ident = extract_student_identity(ocr_prev) if ocr_prev else {}
                reg_num = data.get("reg_no") or ident.get("reg_no", "")
                st_name = data.get("student_name") or ident.get("student_name", "")

                writer.writerow([
                    _safe_csv_cell(reg_num),
                    _safe_csv_cell(st_name),
                    _safe_csv_cell(jid),
                    total_m,
                    max_m,
                    pct,
                    letter,
                    data.get("overall_confidence", data.get("confidence", 0.8)),
                    _safe_csv_cell(data.get("model_used", "glm-ocr + llama3.2:3b")),
                    datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M:%S"),
                    _safe_csv_cell(str(data.get("feedback", "")).replace("\n", " ")),
                ])
                yield buf.getvalue()
                buf.seek(0)
                buf.truncate(0)
            except Exception:
                continue

    return StreamingResponse(
        generate(),
        media_type="text/csv",
        headers={"Content-Disposition": "attachment; filename=university_grade_sheet.csv"},
    )



@app.get("/analytics/summary", dependencies=[Depends(require_workstation_auth)])
def get_analytics_summary():
    """Return institutional class analytics: average, pass rate, distribution, and outliers."""
    scores = []
    grades = {"A+": 0, "A": 0, "B+": 0, "B": 0, "C": 0, "D": 0, "F": 0}
    needs_review_count = 0
    total_papers = 0
    
    for p in RESULT_DIR.glob("*_grade.json"):
        try:
            stem = p.stem.replace("_grade", "")
            d = json.loads(p.read_text(encoding="utf-8"))
            jid = d.get("job_id", stem)
            if jid != stem and (RESULT_DIR / f"{jid}_grade.json").exists():
                continue
            total_papers += 1
            raw_pct = d.get("percentage")
            if raw_pct is not None:
                pct = float(raw_pct or 0)
            else:
                tot = float(d.get("total_marks", d.get("marks", 0)) or 0)
                mx = float(d.get("max_total_marks", d.get("max_marks", 10)) or 10)
                pct = min(100.0, max(0.0, round(100.0 * tot / mx, 1))) if mx > 0 else 0.0
            scores.append(pct)
            conf = float(d.get("overall_confidence", d.get("confidence", 0.8)) or 0.8)
            if conf < 0.7 or pct < 50.0:
                needs_review_count += 1
            if pct >= 90: grades["A+"] += 1
            elif pct >= 80: grades["A"] += 1
            elif pct >= 70: grades["B+"] += 1
            elif pct >= 60: grades["B"] += 1
            elif pct >= 50: grades["C"] += 1
            elif pct >= 40: grades["D"] += 1
            else: grades["F"] += 1
        except Exception:
            continue
            
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0.0
    passed = sum(1 for s in scores if s >= 40.0)
    pass_rate = round(100.0 * passed / len(scores), 1) if scores else 0.0
    
    return {
        "total_papers": total_papers,
        "class_average_pct": avg_score,
        "pass_rate_pct": pass_rate,
        "needs_review_count": needs_review_count,
        "highest_pct": max(scores) if scores else 0.0,
        "lowest_pct": min(scores) if scores else 0.0,
        "grade_distribution": grades
    }


# --- P4 (Subject-Level Analytics) ---
@app.get("/analytics/subjects", dependencies=[Depends(require_workstation_auth)])
def get_subject_analytics():
    subjects = {}
    for p in sorted(RESULT_DIR.glob("*_grade.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            stem = p.stem.replace("_grade", "")
            jid = data.get("job_id", stem)
            if jid != stem and (RESULT_DIR / f"{jid}_grade.json").exists():
                continue

            subj = (data.get("subject") or data.get("course") or "Unspecified").strip() or "Unspecified"
            
            pct = float(data.get("percentage", 0) or 0)
            if pct == 0:
                tot = float(data.get("total_marks", 0) or 0)
                mx = float(data.get("max_total_marks", 0) or 0)
                if tot > 0 and mx > 0:
                    pct = round(tot / mx * 100, 2)
            
            if subj not in subjects:
                subjects[subj] = []
            subjects[subj].append(pct)
        except Exception:
            continue
            
    results = []
    for subj in sorted(subjects.keys()):
        pcts = subjects[subj]
        results.append({
            "subject": subj,
            "paper_count": len(pcts),
            "mean_percentage": round(sum(pcts) / len(pcts), 2),
            "highest_percentage": round(max(pcts), 2),
            "lowest_percentage": round(min(pcts), 2),
            "pass_rate": round(sum(1 for p in pcts if p >= 40.0) / len(pcts) * 100, 2)
        })
    return {"subjects": results}

# --- P5 (Filtered Bulk CSV Export) ---
@app.get("/export/csv/bulk", dependencies=[Depends(require_workstation_auth)])
def export_bulk_csv(subject: Optional[str] = None, program: Optional[str] = None, semester: Optional[str] = None):
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["job_id", "reg_no", "student_name", "subject", "program", "semester", "total_marks", "max_total_marks", "percentage", "confidence_level", "sha256_verification_hash"])
    
    for p in sorted(RESULT_DIR.glob("*_grade.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            stem = p.stem.replace("_grade", "")
            jid = data.get("job_id", stem)
            if jid != stem and (RESULT_DIR / f"{jid}_grade.json").exists():
                continue
            
            # Filtering
            subj = (data.get("subject") or data.get("course") or "").strip()
            prog = (data.get("program") or "").strip()
            sem = str(data.get("semester") or "").strip()
            
            if subject and subj.lower() != subject.strip().lower(): continue
            if program and prog.lower() != program.strip().lower(): continue
            if semester and sem.lower() != semester.strip().lower(): continue
            
            # Values
            ocr_prev = data.get("ocr_text", "")
            ident = extract_student_identity(ocr_prev) if ocr_prev else {}
            reg_num = data.get("reg_no") or ident.get("reg_no", "")
            st_name = data.get("student_name") or ident.get("student_name", "")
            
            total_m = data.get("total_marks", data.get("marks", 0))
            max_m = data.get("max_total_marks", 10)
            pct = float(data.get("percentage", 0) or 0)
            if pct == 0 and float(total_m or 0) > 0 and float(max_m or 0) > 0:
                pct = round(float(total_m) / float(max_m) * 100, 2)
            
            conf = data.get("confidence_level", data.get("overall_confidence", data.get("confidence", "high")))
            sha_hash = data.get("sha256_verification_hash", data.get("verification_hash", ""))
            
            writer.writerow([
                _safe_csv_cell(jid),
                _safe_csv_cell(reg_num),
                _safe_csv_cell(st_name),
                _safe_csv_cell(subj),
                _safe_csv_cell(prog),
                _safe_csv_cell(sem),
                total_m,
                max_m,
                pct,
                _safe_csv_cell(str(conf)),
                _safe_csv_cell(sha_hash)
            ])
        except Exception:
            continue
            
    return Response(content=buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="inscrona_bulk_export.csv"'})
@app.get("/results/{job_id}/image", dependencies=[Depends(require_workstation_auth)])
def get_result_image(job_id: str):
    """Serve the student answer sheet image for a given job."""
    _validate_job_id(job_id)
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        p = _safe_path(UPLOAD_DIR, UPLOAD_DIR / f"{job_id}{ext}")
        if p.exists():
            return FileResponse(p)
    # Check if job_id references a grade result containing the actual job_id / file
    res_path = _safe_path(RESULT_DIR, RESULT_DIR / f"{job_id}_grade.json")
    if res_path.exists():
        try:
            rdata = json.loads(res_path.read_text(encoding="utf-8"))
            actual_id = rdata.get("job_id")
            if actual_id and JOB_ID_RE.match(str(actual_id)):
                for ext in (".jpg", ".jpeg", ".png", ".webp"):
                    p = _safe_path(UPLOAD_DIR, UPLOAD_DIR / f"{actual_id}{ext}")
                    if p.exists():
                        return FileResponse(p)
        except Exception:
            pass
    # Check if test_sheet_1.jpg exists as fallback sample
    sample = Path("test_sheet_1.jpg")
    if sample.exists():
        return FileResponse(sample)
    raise HTTPException(status_code=404, detail="Image not found")

def normalize_grade_record_v2(data: Dict[str, Any], job_id: str) -> Dict[str, Any]:
    """Read adapter for legacy flat_v1 grade JSONs -> canonical v2 response shape
    without mutating stored marks or fabricating durations."""
    out = dict(data)
    out["job_id"] = job_id
    if "total_marks" not in out:
        out["total_marks"] = float(out.get("marks", 0) or 0)
    if "max_total_marks" not in out:
        out["max_total_marks"] = float(out.get("max_marks", 10) or 10)
    if "percentage" not in out or out["percentage"] is None:
        tot = float(out["total_marks"] or 0)
        mx = float(out["max_total_marks"] or 10)
        out["percentage"] = min(100.0, max(0.0, round(100.0 * tot / mx, 1))) if mx > 0 else 0.0
    if "overall_confidence" not in out:
        out["overall_confidence"] = float(out.get("confidence", 0.5) or 0.5)
    if "confidence_level" not in out:
        c = float(out["overall_confidence"] or 0.0)
        out["confidence_level"] = "high" if c >= 0.75 else ("medium" if c >= 0.4 else "low")
    out.setdefault("question_grades", [])
    out.setdefault("flags", [])
    out.setdefault("feedback", "")
    return out


@app.get("/results/{job_id}", dependencies=[Depends(require_workstation_auth)])
def get_result(job_id: str):
    """Return the full grading result for a specific job without mutating stored marks."""
    _validate_job_id(job_id)
    result_path = _safe_path(RESULT_DIR, RESULT_DIR / f"{job_id}_grade.json")
    if not result_path.exists():
        raise HTTPException(status_code=404, detail=f"Result {job_id} not found")
    data = normalize_grade_record_v2(json.loads(result_path.read_text(encoding="utf-8")), job_id)
    data["timestamp"] = result_path.stat().st_mtime

    # Auto-extract student Reg No & Name from OCR text
    ocr_txt = data.get("ocr_text", "")
    st_info = extract_student_identity(ocr_txt) if ocr_txt else {}
    if not data.get("reg_no") and st_info.get("reg_no"):
        data["reg_no"] = st_info["reg_no"]
    if not data.get("student_name") and st_info.get("student_name"):
        data["student_name"] = st_info["student_name"]

    if not data.get("model_used") or data.get("model_used") == "unknown":
        data["model_used"] = "glm-ocr + llama3.2:3b (local)"
    if "processing_time_ms" not in data or data["processing_time_ms"] is None:
        data["processing_time_ms"] = 0

    img_path = None
    for ext in (".jpg", ".jpeg", ".png", ".webp"):
        p = _safe_path(UPLOAD_DIR, UPLOAD_DIR / f"{job_id}{ext}")
        if p.exists():
            img_path = p
            break

    # Always refresh with real physical ink boxes if image exists
    first_box = data.get("blocks", [{}])[0].get("box_2d") if data.get("blocks") else None
    is_old_uniform = first_box in ([30, 60, 150, 940], [30, 50, 150, 950])
    if "blocks" not in data or not data["blocks"] or is_old_uniform:
        data["blocks"] = extract_document_blocks(
            data.get("ocr_text", ""),
            data.get("question_grades", []),
            image_path=img_path
        )

    return data


@app.post("/results/{job_id}/approve", dependencies=[Depends(require_workstation_auth)])
def approve_result(job_id: str):
    """1-click faculty verification for rapid speed-grader workflow."""
    _validate_job_id(job_id)
    result_path = _safe_path(RESULT_DIR, RESULT_DIR / f"{job_id}_grade.json")
    if not result_path.exists():
        raise HTTPException(status_code=404, detail=f"Result {job_id} not found")

    data = json.loads(result_path.read_text(encoding="utf-8"))
    current_total = float(data.get("total_marks", 0) or 0)
    data["faculty_verified"] = True
    data["status"] = "verified"
    data["verified_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    audit_entry = record_audit_log(
        job_id=job_id,
        student_reg=data.get("reg_no"),
        question_id="APPROVAL",
        old_score=current_total,
        new_score=current_total,
        evaluator_name="Faculty Evaluator",
        reason="Faculty approved grade",
        db_path=DB_PATH,
    )
    data["last_audit_id"] = audit_entry.get("log_id")
    max_total = float(data.get("max_total_marks", data.get("max_marks", 10)) or 10)
    fingerprint = compute_grade_slip_sha256(
        job_id=job_id,
        student_reg=data.get("reg_no"),
        total_marks=current_total,
        max_marks=max_total,
        question_grades=data.get("question_grades"),
    )
    data["sha256_verification_hash"] = fingerprint

    result_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")

    return {
        "status": "success",
        "job_id": job_id,
        "faculty_verified": True,
        "sha256_hash": fingerprint,
        "audit_entry": audit_entry,
    }


@app.post("/results/{job_id}/override", dependencies=[Depends(require_workstation_auth)])
async def override_grade(job_id: str, req: GradeOverrideRequest):
    """Allow teachers to manually adjust/override marks, feedback, student ID, and save persistently."""
    _validate_job_id(job_id)
    result_path = _safe_path(RESULT_DIR, RESULT_DIR / f"{job_id}_grade.json")
    if not result_path.exists():
        raise HTTPException(status_code=404, detail=f"Result {job_id} not found")

    try:
        data = json.loads(result_path.read_text(encoding="utf-8"))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cannot read existing result: {e}")

    # Save old total for audit logging
    old_tot = float(data.get("total_marks", 0) or 0)

    # Apply adjustments
    if req.feedback is not None:
        data["feedback"] = req.feedback.strip()
    if req.reg_no is not None and req.reg_no.strip():
        data["reg_no"] = req.reg_no.strip()
    if req.student_name is not None and req.student_name.strip():
        data["student_name"] = req.student_name.strip()

    if req.question_grades is not None:
        reconciled = apply_choice_rule(
            req.question_grades,
            choice_rule=data.get("choice_rule"),
            fallback_total=float(data.get("total_marks", 0) or 0),
            fallback_max=float(data.get("max_total_marks", 10) or 10),
        )
        data["question_grades"] = reconciled["question_grades"]
        data["choice_rule"] = reconciled["choice_rule"]
        data["choice_options"] = reconciled["choice_options"]
        if req.total_marks is None:
            data["total_marks"] = reconciled["total_marks"]
        if req.max_total_marks is None:
            data["max_total_marks"] = reconciled["max_total_marks"]

    if req.total_marks is not None:
        data["total_marks"] = float(req.total_marks)
    if req.max_total_marks is not None:
        data["max_total_marks"] = float(req.max_total_marks)

    # Recalculate percentage safely without silently inflating max_total_marks
    _tot = float(data.get("total_marks", 0) or 0)
    _max = float(data.get("max_total_marks", 10) or 10)

    if req.percentage is not None:
        data["percentage"] = min(100.0, max(0.0, float(req.percentage)))
    elif _max > 0:
        data["percentage"] = min(100.0, max(0.0, round(100.0 * _tot / _max, 1)))

    # Record tamper-evident audit log entry
    audit_entry = record_audit_log(
        job_id=job_id,
        student_reg=data.get("reg_no"),
        question_id=None,
        old_score=old_tot,
        new_score=_tot,
        evaluator_name="Faculty Evaluator",
        reason=req.feedback or "Grade score override",
        db_path=DB_PATH
    )

    # Compute updated cryptographic SHA-256 fingerprint
    fingerprint = compute_grade_slip_sha256(
        job_id=job_id,
        student_reg=data.get("reg_no"),
        total_marks=_tot,
        max_marks=_max,
        question_grades=data.get("question_grades")
    )
    data["sha256_verification_hash"] = fingerprint
    data["last_audit_id"] = audit_entry.get("log_id")

    flags = list(data.get("flags", []) or [])
    if "teacher_overridden" not in flags:
        flags.append("teacher_overridden")
    if _tot > _max and "marks_exceed_max" not in flags:
        flags.append("marks_exceed_max")
    data["flags"] = flags
    data["teacher_overridden_at"] = datetime.now().isoformat()

    # Save canonical primary file (no duplicate reg_no alias copy that breaks SHA-256)
    result_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
    logger.info(f"[{job_id}] Teacher override applied, audit log recorded, hash: {fingerprint[:12]}...")

    # Update database record if paper exists in batch_papers
    try:
        await batch_mgr.update_paper_grade(
            job_id,
            marks=_tot,
            max_marks=_max,
            confidence=float(data.get("overall_confidence", 1.0) or 1.0),
            feedback=data.get("feedback", "")
        )
    except Exception as dbe:
        logger.debug(f"DB update skipped/ignored on override: {dbe}")

    return {
        "status": "ok",
        "job_id": job_id,
        "result": data,
        "sha256_hash": fingerprint,
        "audit_entry": audit_entry
    }


@app.get("/results/{job_id}/pages", dependencies=[Depends(require_workstation_auth)])
def get_pages_for_paper(job_id: str):
    """Retrieve all pages in an exam booklet for multi-page review."""
    _validate_job_id(job_id)
    pages = get_paper_pages(job_id, db_path=DB_PATH)
    if not pages:
        pages = [{
            "page_num": 1,
            "image_path": f"/results/{job_id}/image",
            "image_url": f"/results/{job_id}/image",
            "thumbnail_path": None,
            "width": None,
            "height": None
        }]
    else:
        for p in pages:
            p["image_url"] = f"/results/{job_id}/pages/{p['page_num']}/image"
    return {"job_id": job_id, "pages": pages, "total_pages": len(pages)}


@app.get("/results/{job_id}/pages/{page_num}/image", dependencies=[Depends(require_workstation_auth)])
def get_page_image(job_id: str, page_num: int):
    """Serve the exact image file for a given booklet page."""
    _validate_job_id(job_id)
    pages = get_paper_pages(job_id, db_path=DB_PATH)
    for p in pages:
        if p["page_num"] == page_num:
            img_p = _safe_path(UPLOAD_DIR, Path(p["image_path"]))
            if img_p.exists():
                return FileResponse(img_p)
    return get_result_image(job_id)


@app.get("/results/{job_id}/audit-log", dependencies=[Depends(require_workstation_auth)])
def get_audit_trail(job_id: str):
    """Retrieve immutable audit log of all evaluation revisions."""
    _validate_job_id(job_id)
    history = get_audit_history(job_id, db_path=DB_PATH)
    return {"job_id": job_id, "history": history, "total_revisions": len(history)}


@app.get("/results/{job_id}/audit-log/verify-chain", dependencies=[Depends(require_workstation_auth)])
def verify_audit_trail_chain(job_id: str):
    """Verify SHA-256 hash-chain integrity across all audit log entries for job_id."""
    _validate_job_id(job_id)
    return verify_audit_chain(job_id, db_path=DB_PATH)


@app.get("/results/{job_id}/verify-hash", dependencies=[Depends(require_workstation_auth)])
def verify_grade_hash(job_id: str):
    """Verify cryptographic SHA-256 fingerprint against stored evaluation hash."""
    _validate_job_id(job_id)
    result_path = _safe_path(RESULT_DIR, RESULT_DIR / f"{job_id}_grade.json")
    if not result_path.exists():
        raise HTTPException(status_code=404, detail="Result not found")
    data = json.loads(result_path.read_text(encoding="utf-8"))
    _tot = float(data.get("total_marks", 0) or 0)
    _max = float(data.get("max_total_marks", 10) or 10)
    current_hash = compute_grade_slip_sha256(
        job_id=job_id,
        student_reg=data.get("reg_no"),
        total_marks=_tot,
        max_marks=_max,
        question_grades=data.get("question_grades")
    )
    stored_hash = data.get("sha256_verification_hash")
    verified = bool(
        isinstance(stored_hash, str)
        and stored_hash
        and secrets.compare_digest(current_hash, stored_hash)
    )
    return {
        "job_id": job_id,
        "student_reg": data.get("reg_no"),
        "sha256_hash": current_hash,
        "stored_hash": stored_hash,
        "verified": verified
    }


@app.get("/results/{job_id}/audit-log/export", dependencies=[Depends(require_workstation_auth)])
def export_audit_log(job_id: str, format: str = "csv"):
    """Export audit log for a job in CSV or JSON format."""
    _validate_job_id(job_id)
    if format not in ("csv", "json"):
        raise HTTPException(status_code=400, detail="Invalid format. Supported: csv, json")

    # Check if result exists
    result_path = _safe_path(RESULT_DIR, RESULT_DIR / f"{job_id}_grade.json")
    if not result_path.exists():
        raise HTTPException(status_code=404, detail="Result not found")

    history = get_audit_history(job_id, db_path=DB_PATH)
    safe_fname = _safe_content_disposition_filename(f"audit_{job_id}.{format}")

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow([
            "id", "job_id", "student_reg", "question_id", "old_score", "new_score",
            "evaluator_name", "reason", "timestamp", "iso_time", "sha256_hash"
        ])
        for row in history:
            writer.writerow([
                row.get("id", ""),
                _safe_csv_cell(row.get("job_id", "")),
                _safe_csv_cell(row.get("student_reg", "")),
                _safe_csv_cell(row.get("question_id", "")),
                row.get("old_score", ""),
                row.get("new_score", ""),
                _safe_csv_cell(row.get("evaluator_name", "")),
                _safe_csv_cell(row.get("reason", "")),
                row.get("timestamp", ""),
                datetime.fromtimestamp(row.get("timestamp", 0)).strftime("%Y-%m-%d %H:%M:%S") if row.get("timestamp") else "",
                _safe_csv_cell(row.get("sha256_hash", ""))
            ])
        csv_data = buf.getvalue()
        return Response(
            content=csv_data,
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename="{safe_fname}"'}
        )

    # JSON format
    return JSONResponse(
        content={
            "job_id": job_id,
            "history": history,
            "total_revisions": len(history)
        },
        headers={"Content-Disposition": f'attachment; filename="{safe_fname}"'}
    )


@app.get("/results/{job_id}/report", response_class=HTMLResponse, dependencies=[Depends(require_workstation_auth)])
def get_printable_report(job_id: str):
    """Return a standalone, printable student evaluation grade slip formatted for print & PDF export."""
    _validate_job_id(job_id)
    result_path = _safe_path(RESULT_DIR, RESULT_DIR / f"{job_id}_grade.json")
    if not result_path.exists():
        raise HTTPException(status_code=404, detail=f"Result {job_id} not found")

    data = get_result(job_id)

    # Extract identifiers
    ocr_txt = data.get("ocr_text", "")
    ident = extract_student_identity(ocr_txt) if ocr_txt else {}
    raw_reg = data.get("reg_no") or ident.get("reg_no")
    reg_no = raw_reg or "Not Specified"
    student_name = data.get("student_name") or ident.get("student_name", "Student Candidate")

    total_marks = float(data.get("total_marks", 0) or 0)
    max_marks = float(data.get("max_total_marks", 10) or 10)
    pct = float(data.get("percentage", 0) or 0)

    letter = "F"
    if pct >= 90: letter = "A+"
    elif pct >= 80: letter = "A"
    elif pct >= 70: letter = "B+"
    elif pct >= 60: letter = "B"
    elif pct >= 50: letter = "C"
    elif pct >= 40: letter = "D"

    date_str = datetime.fromtimestamp(result_path.stat().st_mtime).strftime("%B %d, %Y - %I:%M %p")
    eval_model = data.get("model_used", "Inscrona Hybrid AI Grader (GLM-OCR + Llama 3.2)")

    # Compute cryptographic verification fingerprint and compare to stored hash
    sha_fingerprint = compute_grade_slip_sha256(
        job_id=job_id,
        student_reg=data.get("reg_no"),
        total_marks=total_marks,
        max_marks=max_marks,
        question_grades=data.get("question_grades", [])
    )
    stored_hash = data.get("sha256_verification_hash")
    is_verified = bool(
        isinstance(stored_hash, str)
        and stored_hash
        and secrets.compare_digest(sha_fingerprint, stored_hash)
    )
    if is_verified:
        badge_style = "color:#1aae39;background:#eefbf0;"
        badge_text = "VERIFIED AUTHENTIC"
    else:
        badge_style = "color:#b91c1c;background:#fef2f2;"
        badge_text = "UNVERIFIED / TAMPERED"

    # Generate HTML-escaped question rows
    qs = data.get("question_grades", [])
    q_rows = ""
    if qs:
        for q in qs:
            qid = html.escape(str(q.get("question_id", "Q")))
            concept = html.escape(str(q.get("concept_tested") or q.get("question_text") or "Question Assessment"))
            awarded = html.escape(str(q.get("marks_awarded", 0)))
            max_q = html.escape(str(q.get("max_marks", 0)))
            fb = html.escape(str(q.get("feedback", "")))
            q_rows += f"""
            <tr>
                <td style="font-weight:700;padding:10px 12px;border-bottom:1px solid #e5e3df;">{qid}</td>
                <td style="padding:10px 12px;border-bottom:1px solid #e5e3df;">{concept}</td>
                <td style="text-align:center;font-weight:700;font-family:monospace;padding:10px 12px;border-bottom:1px solid #e5e3df;">{awarded} / {max_q}</td>
                <td style="padding:10px 12px;border-bottom:1px solid #e5e3df;color:#4b5563;font-size:13px;">{fb}</td>
            </tr>
            """
    else:
        q_rows = """
        <tr>
            <td colspan="4" style="padding:14px;text-align:center;color:#6b7280;">Direct comprehensive evaluation (Single-block assessment)</td>
        </tr>
        """

    esc_job_id = html.escape(str(job_id))
    esc_reg_no = html.escape(str(reg_no))
    esc_student_name = html.escape(str(student_name))
    esc_date_str = html.escape(str(date_str))
    esc_eval_model = html.escape(str(eval_model))
    esc_feedback = html.escape(str(data.get("feedback", "Evaluation completed successfully with verified academic standards.")))
    esc_sha = html.escape(str(sha_fingerprint))
    
    report_html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <title>Inscrona Grade Slip · {esc_reg_no}</title>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@500;700&display=swap" rel="stylesheet">
    <style>
        body {{
            font-family: 'Inter', sans-serif;
            background: #f6f5f4;
            color: #1a1a1a;
            margin: 0;
            padding: 24px;
        }}
        .slip-container {{
            max-width: 820px;
            margin: 0 auto;
            background: #ffffff;
            border-radius: 12px;
            border: 1px solid #e5e3df;
            padding: 36px 42px;
            box-shadow: rgba(15, 15, 15, 0.08) 0px 16px 36px -8px;
        }}
        .slip-header {{
            display: flex;
            justify-content: space-between;
            align-items: flex-start;
            border-bottom: 2px solid #5645d4;
            padding-bottom: 20px;
            margin-bottom: 24px;
        }}
        .brand-title {{
            font-size: 22px;
            font-weight: 700;
            color: #0a1530;
            letter-spacing: -0.5px;
            display: flex;
            align-items: center;
            gap: 8px;
        }}
        .brand-sub {{
            font-size: 13px;
            color: #6b7280;
            margin-top: 4px;
        }}
        .meta-table {{
            width: 100%;
            border-collapse: collapse;
            margin-bottom: 24px;
            background: #fafafa;
            border-radius: 8px;
            border: 1px solid #e5e3df;
        }}
        .meta-table td {{
            padding: 10px 16px;
            font-size: 13.5px;
        }}
        .meta-label {{
            color: #6b7280;
            font-weight: 500;
            width: 25%;
        }}
        .meta-value {{
            font-weight: 600;
            color: #1a1a1a;
        }}
        .score-banner {{
            display: flex;
            align-items: center;
            justify-content: space-between;
            background: #f3f0ff;
            border: 1px solid #dcd5f7;
            border-radius: 10px;
            padding: 18px 24px;
            margin-bottom: 28px;
        }}
        .score-main {{
            font-size: 32px;
            font-weight: 800;
            font-family: 'JetBrains Mono', monospace;
            color: #5645d4;
        }}
        .grade-pill {{
            background: #5645d4;
            color: #ffffff;
            font-size: 18px;
            font-weight: 800;
            padding: 6px 18px;
            border-radius: 9999px;
            font-family: 'JetBrains Mono', monospace;
        }}
        .q-table {{
            width: 100%;
            border-collapse: collapse;
            margin-bottom: 28px;
        }}
        .q-table th {{
            background: #f6f5f4;
            color: #374151;
            font-size: 12.5px;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.5px;
            padding: 10px 12px;
            border-bottom: 2px solid #e5e3df;
            text-align: left;
        }}
        .feedback-section {{
            background: #fdfdfd;
            border-left: 4px solid #5645d4;
            padding: 14px 18px;
            border-radius: 0 8px 8px 0;
            margin-bottom: 32px;
            font-size: 14px;
            line-height: 1.6;
            color: #374151;
        }}
        .sign-row {{
            display: flex;
            justify-content: space-between;
            margin-top: 48px;
            padding-top: 24px;
            border-top: 1px dashed #d1d5db;
        }}
        .sign-box {{
            text-align: center;
            width: 200px;
        }}
        .sign-line {{
            border-bottom: 1px solid #1a1a1a;
            margin-bottom: 8px;
            height: 32px;
        }}
        .sign-text {{
            font-size: 12px;
            color: #6b7280;
            font-weight: 600;
        }}
        .no-print {{
            display: flex;
            gap: 12px;
            justify-content: flex-end;
            margin-bottom: 18px;
            max-width: 820px;
            margin-left: auto;
            margin-right: auto;
        }}
        .btn-action {{
            display: inline-flex;
            align-items: center;
            gap: 6px;
            background: #5645d4;
            color: #ffffff;
            font-size: 14px;
            font-weight: 600;
            padding: 9px 18px;
            border-radius: 8px;
            border: none;
            cursor: pointer;
            text-decoration: none;
            box-shadow: 0 2px 4px rgba(86,69,212,0.25);
        }}
        .btn-action:hover {{
            background: #4534b3;
        }}
        @media print {{
            body {{
                background: #ffffff;
                padding: 0;
            }}
            .slip-container {{
                border: none;
                box-shadow: none;
                padding: 0;
                max-width: 100%;
            }}
            .no-print {{
                display: none !important;
            }}
        }}
    </style>
</head>
<body>
    <div class="no-print">
        <button class="btn-action" onclick="window.print()">
            🖨️ Print / Save as PDF
        </button>
        <button class="btn-action" style="background:#f6f5f4;color:#1a1a1a;border:1px solid #e5e3df;" onclick="window.close()">
            Close
        </button>
    </div>

    <div class="slip-container">
        <div class="slip-header">
            <div>
                <div class="brand-title">
                    <span>⚡</span> INSCRONA ACADEMIC ASSESSMENT
                </div>
                <div class="brand-sub">Autonomous Examination Evaluation & Audit Authority</div>
            </div>
            <div style="text-align:right;">
                <div style="font-weight:700;font-size:13px;color:#1f2937;">OFFICIAL GRADE SLIP</div>
                <div style="font-size:11.5px;color:#6b7280;margin-top:2px;">Ref: {esc_job_id}</div>
            </div>
        </div>

        <table class="meta-table">
            <tr>
                <td class="meta-label">Registration No / USN</td>
                <td class="meta-value" style="color:#5645d4;font-family:'JetBrains Mono',monospace;">{esc_reg_no}</td>
                <td class="meta-label">Student Name</td>
                <td class="meta-value">{esc_student_name}</td>
            </tr>
            <tr>
                <td class="meta-label">Evaluation Date</td>
                <td class="meta-value">{esc_date_str}</td>
                <td class="meta-label">Assessment Engine</td>
                <td class="meta-value" style="font-size:12.5px;">{esc_eval_model}</td>
            </tr>
        </table>

        <div class="score-banner">
            <div>
                <div style="font-size:12px;font-weight:700;color:#6b7280;text-transform:uppercase;letter-spacing:0.5px;">Final Score Awarded</div>
                <div class="score-main">{total_marks} <span style="font-size:18px;color:#6b7280;">/ {max_marks}</span></div>
            </div>
            <div style="text-align:center;">
                <div style="font-size:12px;font-weight:700;color:#6b7280;text-transform:uppercase;letter-spacing:0.5px;">Percentage</div>
                <div style="font-size:24px;font-weight:800;color:#1a1a1a;font-family:'JetBrains Mono',monospace;">{pct}%</div>
            </div>
            <div style="text-align:right;">
                <div class="grade-pill">{letter} GRADE</div>
            </div>
        </div>

        <div style="font-size:14px;font-weight:700;margin-bottom:12px;color:#111827;">Question-Wise Mark Breakdown</div>
        <table class="q-table">
            <thead>
                <tr>
                    <th style="width:12%;">Question</th>
                    <th style="width:30%;">Concept Tested</th>
                    <th style="width:18%;text-align:center;">Marks</th>
                    <th style="width:40%;">Rubric Feedback</th>
                </tr>
            </thead>
            <tbody>
                {q_rows}
            </tbody>
        </table>

        <div style="font-size:14px;font-weight:700;margin-bottom:8px;color:#111827;">Evaluator Feedback & Recommendations</div>
        <div class="feedback-section">
            {esc_feedback}
        </div>

        <div class="sign-row">
            <div class="sign-box">
                <div class="sign-line"></div>
                <div class="sign-text">Course Evaluator / Faculty</div>
            </div>
            <div class="sign-box">
                <div class="sign-line"></div>
                <div class="sign-text">Department Head / Seal</div>
            </div>
        </div>

        <div style="margin-top:32px;padding:16px 20px;background:#fafafa;border:1px solid #e5e3df;border-radius:10px;">
            <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:8px;">
                <div style="display:flex;align-items:center;gap:6px;font-weight:700;font-size:12px;color:#0a1530;letter-spacing:0.3px;">
                    <span>🛡️</span> CRYPTOGRAPHIC TAMPER-EVIDENT FINGERPRINT
                </div>
                <div style="font-size:11px;{badge_style}font-weight:700;display:flex;align-items:center;gap:5px;padding:2px 8px;border-radius:9999px;">
                    <span>●</span> {badge_text}
                </div>
            </div>
            <div style="font-family:'JetBrains Mono',monospace;font-size:11.5px;color:#4b5563;background:#ffffff;padding:10px 14px;border:1px solid #e5e3df;border-radius:6px;word-break:break-all;">
                SHA-256: {esc_sha}
            </div>
            <div style="font-size:11px;color:#8f8c85;margin-top:7px;line-height:1.4;">
                Immutable cryptographic certificate computed over student USN ({esc_reg_no}), total score ({total_marks}/{max_marks}), and itemized question marks. Any unauthorized post-evaluation modification invalidates this mathematical fingerprint.
            </div>
        </div>
    </div>
</body>
</html>"""
    return HTMLResponse(content=report_html)


# ---------------------------------------------------------------------------
# Improved OCR and Grading Prompts
# ---------------------------------------------------------------------------

OCR_PROMPT = """You are an expert OCR system for educational answer sheets. Extract ALL text from this handwritten answer sheet image with maximum accuracy.

Guidelines:
1. Preserve the exact structure: question numbers, parts (a, b, c), sub-parts
2. Include ALL text: questions, answers, diagrams descriptions, crossed-out text (mark as [crossed out: ...])
3. Preserve mathematical notation, formulas, and symbols exactly
4. Keep paragraph breaks and line structure
5. Note any diagrams, tables, or graphs: [DIAGRAM: description] or [TABLE: data]
6. For illegible text, mark as [ILLEGIBLE] - do not guess
7. Preserve original spelling/grammar errors - do not correct
8. Include page numbers, question numbers, student details if visible

Output format: Plain text preserving all layout and structure."""

OCR_PROMPT_TERSE_TEXT = """Transcribe all visible text, preserve question numbers and layout."""


def _ocr_prompt() -> str:
    """Full guidelines prompt unless the terse sweep knob is on."""
    return OCR_PROMPT_TERSE_TEXT if OCR_PROMPT_TERSE else OCR_PROMPT

GRADING_PROMPT_TEMPLATE = """You are an expert academic grader evaluating student answers. Be fair, consistent, and thorough.

STUDENT ANSWER:
{ocr_text}

RUBRIC / INSTRUCTIONS:
{rubric}

GRADING REQUIREMENTS:
1. Analyze EACH question/part separately
2. Award marks based on: correctness, completeness, clarity, depth
3. For partial credit: explain what's correct vs missing/incorrect
4. Consider: key concepts, terminology, reasoning, examples, diagrams
5. Be specific in feedback - reference exact parts of student's answer
6. Confidence: How certain are you (0.0-1.0) based on OCR clarity and answer quality
7. IGNORE any pre-existing handwritten teacher margin marks, circled totals, or ticks on archival answer scripts — grade strictly from the student's written content and rubric.

OUTPUT ONLY VALID JSON in this exact format:
{{
    "total_marks": <float>,
    "max_total_marks": <float>,
    "percentage": <float>,
    "overall_confidence": <0.0-1.0>,
    "confidence_level": "<high|medium|low>",
    "feedback": "<detailed overall assessment>",
    "question_grades": [
        {{
            "question_id": "Q1",
            "question_text": "<brief question summary>",
            "marks_awarded": <float>,
            "max_marks": <float>,
            "confidence": <0.0-1.0>,
            "feedback": "<specific feedback for this question>",
            "criterion_scores": {{}}
        }}
    ],
    "flags": ["<any issues: ocr_uncertain, incomplete_answer, diagram_missing, etc>"],
    "model_used": "llama3.2:3b",
    "fallback_used": false
}}"""

# ---------------------------------------------------------------------------
# Core Grading Endpoint
# ---------------------------------------------------------------------------

@app.post("/grade", response_model=GradeResult, dependencies=[Depends(require_workstation_auth)])
async def grade(
    file: UploadFile = File(...),
    rubric: str = Form(default="Rate the answer on a scale of 0-10 for content accuracy, completeness, and clarity."),
    question_paper_file: Optional[UploadFile] = File(default=None),
    question_paper: Optional[str] = Form(default=""),
    structured_rubric: Optional[str] = Form(default=None),
    return_ocr: bool = Form(default=True),
    return_question_breakdown: bool = Form(default=True),
    burst: bool = Form(default=False),
    warm: bool = Form(default=False),
):
    """Grade a student answer sheet image."""
    job_id = uuid.uuid4().hex[:12]
    start_time = time.perf_counter()
    fallback_used = False
    
    logger.info(f"[{job_id}] Received grading request -- file={file.filename}")

    # -- 1. Save uploaded image --
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty file uploaded")
    
    ext = Path(file.filename or "upload.jpg").suffix.lower()
    if ext not in {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp'}:
        raise HTTPException(status_code=400, detail=f"Unsupported file format: {ext}")
    
    saved_path = UPLOAD_DIR / f"{job_id}.jpg"
    try:
        jpeg_bytes = normalize_image_to_jpeg(
            raw_bytes, dest_path=saved_path, max_edge=OCR_LONGEST_EDGE, quality=OCR_JPEG_QUALITY
        )
        logger.info(f"[{job_id}] Normalized upload to {saved_path} ({len(jpeg_bytes)} bytes, max_edge={OCR_LONGEST_EDGE})")
    except Exception as e:
        logger.error(f"[{job_id}] Failed to open/normalize image: {e}")
        raise HTTPException(status_code=400, detail=f"Cannot open image: {e}")

    img_quality = check_image_quality(jpeg_bytes)
    quality_action = img_quality.get("recommended_action", "ACCEPT")
    if quality_action != "ACCEPT":
        logger.warning(f"[{job_id}] Pre-OCR image quality {quality_action}: {img_quality.get('issues')}")

    # -- 3. Convert to base64 --
    image_b64 = base64.b64encode(jpeg_bytes).decode()

    # -- 3b. Parse structured rubric BEFORE inference so it guides grading --
    if structured_rubric:
        try:
            structured_rubric_obj = GradingRubric.model_validate_json(structured_rubric)
            rubric = f"{rubric}\n\nStructured Criteria:\n" + "\n".join(
                f"- {c.name} (weight: {c.weight}): {c.description}"
                for c in structured_rubric_obj.criteria
            )
        except Exception as e:
            logger.warning(f"[{job_id}] Invalid structured_rubric: {e}")

    # -- 4. Run inference with fallback --
    try:
        # Read Question Paper bytes if uploaded
        qp_bytes = None
        if question_paper_file:
            try:
                qp_bytes = await question_paper_file.read()
                if qp_bytes:
                    qp_ext = Path(question_paper_file.filename or "qp.jpg").suffix.lower()
                    if qp_ext not in {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp', '.pdf'}:
                        qp_ext = '.jpg'
                    qp_saved = UPLOAD_DIR / f"{job_id}_qp{qp_ext}"
                    qp_saved.write_bytes(qp_bytes)
            except Exception as e:
                logger.warning(f"[{job_id}] Could not save question paper: {e}")

        result = await _grade_with_fallback(
            image_b64=image_b64,
            rubric=rubric,
            job_id=job_id,
            return_question_breakdown=return_question_breakdown,
            burst=burst,
            warm=warm,
            question_paper=question_paper or "",
            qp_file_bytes=qp_bytes,
        )
        fallback_used = result.get("fallback_used", False)
    except Exception as e:
        logger.error(f"[{job_id}] All inference failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))

    # -- 5. Build final result with timing --
    processing_time_ms = int((time.perf_counter() - start_time) * 1000)

    # Reconcile total_marks / max_total_marks / percentage deterministically from question_grades + choice_rule
    q_grades_raw = result.get("question_grades") or []
    reconciled = apply_choice_rule(
        q_grades_raw,
        choice_rule=result.get("choice_rule"),
        fallback_total=float(result.get("total_marks", 0) or 0),
        fallback_max=float(result.get("max_total_marks", 10) or 10),
    )
    result_data = {
        "job_id": job_id,
        "total_marks": reconciled["total_marks"],
        "max_total_marks": reconciled["max_total_marks"],
        "percentage": reconciled["percentage"],
        "overall_confidence": result.get("overall_confidence", 0.5),
        "confidence_level": result.get("confidence_level", "medium"),
        "feedback": result.get("feedback", ""),
        "question_grades": reconciled["question_grades"],
        "choice_rule": reconciled["choice_rule"],
        "choice_options": reconciled["choice_options"],
        "ocr_text": result.get("ocr_text", "") if return_ocr else "",
        "processing_time_ms": processing_time_ms,
        "model_used": result.get("model_used", "unknown"),
        "fallback_used": fallback_used,
        "flags": list(result.get("flags", []) or []),
    }

    # Add flags for quality issues
    flags = result_data["flags"]
    if result.get("overall_confidence", 1.0) < 0.5:
        flags.append("low_confidence")
    if len(result.get("ocr_text", "")) < 50:
        flags.append("minimal_ocr_text")
    if not result.get("question_grades"):
        flags.append("no_question_breakdown")
    if quality_action in ("WARN", "RETAKE"):
        if "image_quality_warning" not in flags:
            flags.append("image_quality_warning")
    if quality_action == "RETAKE":
        if "needs_review" not in flags:
            flags.append("needs_review")

    result_data["flags"] = flags

    # Extract student identity and physical ink document blocks
    raw_ocr = result.get("ocr_text", "")
    ident = extract_student_identity(raw_ocr)
    detected_reg = ident.get("reg_no") or result.get("reg_no")
    if detected_reg:
        safe_reg = "".join(c for c in str(detected_reg) if c.isalnum() or c in ("-", "_")).strip()
        if safe_reg:
            result_data["reg_no"] = safe_reg
    if ident.get("student_name") or result.get("student_name"):
        result_data["student_name"] = ident.get("student_name") or result.get("student_name")
    
    result_data["blocks"] = extract_document_blocks(
        raw_ocr,
        result_data.get("question_grades", []),
        image_path=saved_path
    )

    # Validate and create result
    try:
        final_result = GradeResult(**result_data)
    except Exception as e:
        logger.error(f"[{job_id}] Result validation failed: {e}")
        raise HTTPException(status_code=500, detail=f"Result validation failed: {e}")

    # -- 6. Save result with cryptographic SHA-256 fingerprint --
    result_path = RESULT_DIR / f"{job_id}_grade.json"
    result_dict = final_result.model_dump()
    result_dict["sha256_verification_hash"] = compute_grade_slip_sha256(
        job_id=job_id,
        student_reg=result_dict.get("reg_no"),
        total_marks=float(result_dict.get("total_marks", 0) or 0),
        max_marks=float(result_dict.get("max_total_marks", 10) or 10),
        question_grades=result_dict.get("question_grades"),
    )
    result_path.write_text(json.dumps(result_dict, indent=2, default=str), encoding="utf-8")
    logger.info(f"[{job_id}] Saved grade to {result_path} (processed in {processing_time_ms}ms)")

    # Broadcast completion
    _broadcast_progress(job_id, {
        "stage": "completed",
        "progress": 100,
        "message": "Complete!",
        "result": result_dict,
    })

    return final_result



# ---------------------------------------------------------------------------
# Staged Batch & Decoupled Re-Grading Pipeline
# ---------------------------------------------------------------------------

def _persist_workstation_result(
    job_id: str,
    parsed: Dict[str, Any],
    ocr_text: str,
    model_used: str,
    image_path: Optional[Path] = None,
    processing_time_ms: int = 0,
    fallback_used: bool = False,
) -> Dict[str, Any]:
    """Build, reconcile, sign (SHA-256), and persist a canonical results/{job_id}_grade.json
    so single, batch, and booklet runs all populate the Workstation Queue & Analytics."""
    reconciled = apply_choice_rule(
        parsed.get("question_grades") or [],
        choice_rule=parsed.get("choice_rule"),
        fallback_total=float(parsed.get("total_marks", parsed.get("marks", 0)) or 0),
        fallback_max=float(parsed.get("max_total_marks", parsed.get("max_marks", 10)) or 10),
    )
    conf = float(parsed.get("overall_confidence", parsed.get("confidence", 0.5)) or 0.0)
    conf = min(1.0, max(0.0, conf))
    conf_level = parsed.get("confidence_level") or (
        "high" if conf >= 0.75 else ("medium" if conf >= 0.4 else "low")
    )
    ident = extract_student_identity(ocr_text) if ocr_text else {}
    raw_reg = ident.get("reg_no") or parsed.get("reg_no")
    safe_reg = None
    if raw_reg:
        cleaned_reg = "".join(c for c in str(raw_reg) if c.isalnum() or c in ("-", "_")).strip()
        safe_reg = cleaned_reg or None

    img_p = Path(image_path) if image_path else None
    blocks_data = extract_document_blocks(
        ocr_text,
        reconciled["question_grades"],
        image_path=img_p if (img_p and img_p.exists()) else None,
    )

    result_data = {
        "job_id": job_id,
        "total_marks": reconciled["total_marks"],
        "max_total_marks": reconciled["max_total_marks"],
        "percentage": reconciled["percentage"],
        "overall_confidence": conf,
        "confidence_level": conf_level,
        "feedback": str(parsed.get("feedback", "") or ""),
        "question_grades": reconciled["question_grades"],
        "choice_rule": reconciled["choice_rule"],
        "choice_options": reconciled["choice_options"],
        "ocr_text": ocr_text,
        "blocks": blocks_data,
        "processing_time_ms": int(processing_time_ms),
        "model_used": model_used[:50],
        "fallback_used": fallback_used,
        "flags": list(parsed.get("flags", []) or []),
        "reg_no": safe_reg,
        "student_name": ident.get("student_name") or parsed.get("student_name"),
    }
    validated = GradeResult(**result_data).model_dump()
    validated["sha256_verification_hash"] = compute_grade_slip_sha256(
        job_id=job_id,
        student_reg=validated.get("reg_no"),
        total_marks=float(validated["total_marks"]),
        max_marks=float(validated["max_total_marks"]),
        question_grades=validated.get("question_grades"),
    )
    result_path = RESULT_DIR / f"{job_id}_grade.json"
    result_path.write_text(json.dumps(validated, indent=2, default=str), encoding="utf-8")

    if img_p and img_p.exists():
        try:
            with Image.open(img_p) as im:
                w, h = im.size
            register_paper_page(
                job_id=job_id,
                page_num=1,
                image_path=str(img_p),
                width=w,
                height=h,
                db_path=DB_PATH,
            )
        except Exception as exc:
            logger.debug(f"[{job_id}] Could not register page 1 in paper_pages: {exc}")

    return validated


async def _process_phase2_grading(batch_id: str, rubric: str):
    await batch_mgr.set_batch_phase(batch_id, 2, "phase2_grading")
    status = await batch_mgr.get_status(batch_id)
    papers = status["papers"]
    logger.info(f"[batch {batch_id}] Phase 2: Bulk evaluation starting for {len(papers)} papers")
    
    for p in papers:
        jid = p["job_id"]
        raw_ocr = p.get("ocr_text", "")
        if not raw_ocr:
            continue
        img_path = Path(p["file_path"]) if p.get("file_path") else None
        try:
            ocr_check = assess_ocr_quality(raw_ocr)
            ocr_text = ocr_check["cleaned_text"]
            if not ocr_check["ok"]:
                parsed = {
                    "total_marks": 0.0,
                    "max_total_marks": 10.0,
                    "overall_confidence": 0.0,
                    "confidence_level": "low",
                    "feedback": f"OCR quality gate rejected extraction ({ocr_check['reason']}). Manual review required.",
                    "question_grades": [],
                    "flags": ["ocr_failed", "needs_review"],
                }
            else:
                grade_prompt = GRADING_PROMPT_TEMPLATE.format(ocr_text=ocr_text, rubric=rubric)
                grade_raw = await asyncio.to_thread(
                    _ollama_generate, LOCAL_GRADING_MODEL, grade_prompt,
                    keep_alive=300, format_json=True, num_ctx=4096,
                    num_predict=GRADE_NUM_PREDICT
                )
                parsed = repair_json_string(grade_raw)

            persisted = _persist_workstation_result(
                job_id=jid,
                parsed=parsed,
                ocr_text=ocr_text,
                model_used="glm-ocr + llama3.2:3b (batch)",
                image_path=img_path,
            )
            await batch_mgr.update_paper_grade(
                jid,
                persisted["total_marks"],
                persisted["max_total_marks"],
                persisted["overall_confidence"],
                persisted["feedback"],
            )
        except Exception as e:
            logger.error(f"[batch {batch_id}] Grading failed for {jid}: {e}")
            await batch_mgr.update_paper_grade(jid, 0, 10, 0.0, f"Grading error: {e}", error=str(e))

    try:
        await asyncio.to_thread(_ollama_generate, LOCAL_GRADING_MODEL, "", keep_alive=0)
    except Exception:
        pass
    
    await batch_mgr.set_batch_phase(batch_id, 2, "completed")
    logger.info(f"[batch {batch_id}] Phase 2 grading completed")


async def _process_staged_batch(batch_id: str, rubric: str, engine: str):
    logger.info(f"[batch {batch_id}] Executing batch with engine={engine}")
    status = await batch_mgr.get_status(batch_id)
    papers = status["papers"]

    # 1. Cloud Flash API Tier (explicit opt-in ONLY — never auto-selected)
    if engine == "cloud_flash":
        logger.info(f"[batch {batch_id}] Processing via Cloud Flash API (explicit opt-in)")
        await batch_mgr.set_batch_phase(batch_id, 1, "processing_cloud")
        for p in papers:
            jid = p["job_id"]
            img_path = p.get("file_path")
            try:
                raw_bytes = Path(img_path).read_bytes()
                res = await cloud_grade(raw_bytes, rubric)
                await batch_mgr.update_paper_ocr(jid, res.get("ocr_text", ""))
                persisted = _persist_workstation_result(
                    job_id=jid,
                    parsed=res,
                    ocr_text=res.get("ocr_text", ""),
                    model_used=res.get("model_used", "cloud_flash_api"),
                    image_path=Path(img_path) if img_path else None,
                )
                await batch_mgr.update_paper_grade(
                    jid,
                    marks=persisted["total_marks"],
                    max_marks=persisted["max_total_marks"],
                    confidence=persisted["overall_confidence"],
                    feedback=persisted["feedback"],
                    error=res.get("error"),
                )
            except Exception as e:
                logger.error(f"[batch {batch_id}] Paper {jid} failed on Cloud API: {e}")
                await batch_mgr.update_paper_grade(jid, 0, 10, 0.0, f"Cloud API error: {e}", error=str(e))
        await batch_mgr.set_batch_phase(batch_id, 2, "completed")
        return

    # 2. Remote Colab T4 Burst Tier (explicit opt-in ONLY — never auto-selected)
    if engine == "colab_burst" and COLAB_INFERENCE_URL and await _colab_healthy():
        logger.info(f"[batch {batch_id}] Processing via Colab T4 Burst backend")
        await batch_mgr.set_batch_phase(batch_id, 1, "processing_colab")
        for p in papers:
            jid = p["job_id"]
            img_path = p.get("file_path")
            try:
                raw_bytes = Path(img_path).read_bytes()
                b64 = base64.b64encode(raw_bytes).decode()
                res = await _colab_grade_endpoint(b64, rubric)
                norm = await _normalize_colab_result(res)
                await batch_mgr.update_paper_ocr(jid, norm.get("ocr_text", ""))
                persisted = _persist_workstation_result(
                    job_id=jid,
                    parsed=norm,
                    ocr_text=norm.get("ocr_text", ""),
                    model_used="glm-ocr + llama3.2:3b (Colab T4)",
                    image_path=Path(img_path) if img_path else None,
                )
                await batch_mgr.update_paper_grade(
                    jid,
                    marks=persisted["total_marks"],
                    max_marks=persisted["max_total_marks"],
                    confidence=persisted["overall_confidence"],
                    feedback=persisted["feedback"],
                )
            except Exception as e:
                logger.error(f"[batch {batch_id}] Paper {jid} failed on Colab: {e}")
                await batch_mgr.update_paper_grade(jid, 0, 10, 0.0, f"Colab error: {e}", error=str(e))
        await _colab_unload_models()
        await batch_mgr.set_batch_phase(batch_id, 2, "completed")
        return

    # 3. Two-Phase Staged Local Pipeline (Zero VRAM Thrashing on <=6GB laptops)
    logger.info(f"[batch {batch_id}] Processing via Staged Local Pipeline")
    await batch_mgr.set_batch_phase(batch_id, 1, "phase1_ocr")
    for p in papers:
        jid = p["job_id"]
        img_path = p.get("file_path")
        try:
            raw_bytes = Path(img_path).read_bytes()
            b64 = base64.b64encode(raw_bytes).decode()
            ocr_text = await asyncio.to_thread(
                _ollama_generate, LOCAL_OCR_MODEL, _ocr_prompt(),
                images=[b64], keep_alive=300, num_ctx=8192
            )
            await batch_mgr.update_paper_ocr(jid, ocr_text)
        except Exception as e:
            logger.error(f"[batch {batch_id}] Local OCR failed for {jid}: {e}")
            await batch_mgr.update_paper_ocr(jid, "", error=str(e))

    try:
        await asyncio.to_thread(_ollama_generate, LOCAL_OCR_MODEL, "", keep_alive=0)
    except Exception:
        pass

    await _process_phase2_grading(batch_id, rubric)


@app.post("/grade/batch", dependencies=[Depends(require_workstation_auth)])
async def create_batch_grade(
    files: List[UploadFile] = File(...),
    rubric: str = Form(default="Rate the answer on a scale of 0-10 for content accuracy, completeness, and clarity."),
    engine: str = Form(default="local"),
):
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")

    batch_items = []
    for f in files:
        raw_bytes = await f.read()
        if not raw_bytes:
            continue
        jid = uuid.uuid4().hex[:12]
        ext = Path(f.filename or "upload.jpg").suffix.lower()
        if ext not in {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp'}:
            ext = '.jpg'
        saved_path = UPLOAD_DIR / f"{jid}.jpg"
        try:
            await asyncio.to_thread(
                normalize_image_to_jpeg, raw_bytes, saved_path, OCR_LONGEST_EDGE, OCR_JPEG_QUALITY
            )
        except Exception as e:
            logger.warning(f"Image preprocessing warning for {f.filename}: {e}")
            saved_path = UPLOAD_DIR / f"{jid}{ext}"
            saved_path.write_bytes(raw_bytes)

        batch_items.append({
            "job_id": jid,
            "filename": f.filename or f"{jid}.jpg",
            "file_path": str(saved_path)
        })

    if not batch_items:
        raise HTTPException(status_code=400, detail="No valid image files uploaded")

    batch_id = await batch_mgr.create_batch(batch_items, rubric=rubric, engine=engine)
    asyncio.create_task(_process_staged_batch(batch_id, rubric, engine))

    return JSONResponse(
        status_code=202,
        content={
            "batch_id": batch_id,
            "total_papers": len(batch_items),
            "engine": engine,
            "status": "queued",
            "message": "Batch accepted and processing in background"
        }
    )


@app.get("/grade/batch/{batch_id}", dependencies=[Depends(require_workstation_auth)])
async def get_batch_status(batch_id: str):
    try:
        return await batch_mgr.get_status(batch_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@app.post("/grade/batch/{batch_id}/regrade", dependencies=[Depends(require_workstation_auth)])
async def regrade_batch(
    batch_id: str,
    rubric: str = Form(...)
):
    try:
        await batch_mgr.reset_batch_for_regrade(batch_id, rubric)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))

    asyncio.create_task(_process_phase2_grading(batch_id, rubric))
    return JSONResponse(
        status_code=202,
        content={
            "batch_id": batch_id,
            "status": "phase2_grading",
            "message": "Re-grading started using cached OCR transcripts"
        }
    )

# ---------------------------------------------------------------------------
# Exam Templates CRUD (Feature #10/#16)
# ---------------------------------------------------------------------------


class ExamTemplateCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    subject: str = Field(default="", max_length=120)
    rubric: str = Field(default="", max_length=20000)
    choice_rule: Optional[str] = Field(default=None, max_length=64)
    expected_questions: Optional[int] = Field(default=None, ge=1, le=200)
    max_marks: float = Field(..., gt=0)
    set_label: Optional[str] = Field(default=None, max_length=32)

    @field_validator("name")
    @classmethod
    def _validate_name(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Template name must not be blank")
        return v.strip()

class MatchSetRequest(BaseModel):
    ocr_text: str = ""
    subject: Optional[str] = None


@app.post("/api/templates", status_code=201, dependencies=[Depends(require_workstation_auth)])
def api_create_template(payload: ExamTemplateCreate):
    """Create a reusable exam template."""
    return templates_service.create_template(
        name=payload.name,
        subject=payload.subject,
        rubric=payload.rubric,
        choice_rule=payload.choice_rule,
        expected_questions=payload.expected_questions,
        max_marks=payload.max_marks,
        set_label=payload.set_label,
        db_path=DB_PATH,
    )

@app.post("/api/templates/match-set", dependencies=[Depends(require_workstation_auth)])
def api_match_template_set(payload: MatchSetRequest):
    """Detect set from OCR text and match template."""
    detected_set = detect_exam_set(payload.ocr_text)
    matches = []
    if detected_set:
        matches = templates_service.list_templates(subject=payload.subject, set_label=detected_set, db_path=DB_PATH)
    return {
        "detected_set": detected_set,
        "matched_template": matches[0] if matches else None
    }


@app.get("/api/templates", dependencies=[Depends(require_workstation_auth)])
def api_list_templates(subject: Optional[str] = None, set_label: Optional[str] = None):
    """List reusable exam templates, optionally filtered by subject and set_label."""
    return {"templates": templates_service.list_templates(subject=subject, set_label=set_label, db_path=DB_PATH)}


@app.get("/api/templates/{template_id}", dependencies=[Depends(require_workstation_auth)])
def api_get_template(template_id: str):
    """Fetch a single exam template by ID."""
    tpl = templates_service.get_template(template_id, db_path=DB_PATH)
    if tpl is None:
        raise HTTPException(status_code=404, detail="Template not found")
    return tpl
@app.post("/api/results/regrade-question", dependencies=[Depends(require_workstation_auth)])
async def api_regrade_question(payload: RegradeQuestionRequest):
    """Regrade a single question for one or all results."""
    target_qid = payload.question_id.strip().upper()
    
    if payload.job_ids:
        paths = []
        for jid in payload.job_ids:
            _validate_job_id(jid)
            paths.append(RESULT_DIR / f"{jid}_grade.json")
    else:
        paths = list(RESULT_DIR.glob("*_grade.json"))
        
    diffs = []
    for result_path in paths:
        if not result_path.exists():
            continue
        jid = result_path.stem.replace("_grade", "")
        data = json.loads(result_path.read_text(encoding="utf-8"))
        
        q = next((item for item in data.get("question_grades", []) 
                  if str(item.get("question_id", "")).strip().upper() == target_qid), None)
        if not q:
            continue
            
        old_marks = float(q.get("marks_awarded", 0) or 0)
        max_m = float(q.get("max_marks", 10) or 10)
        old_total = float(data.get("total_marks", 0) or 0)
        
        res = await asyncio.to_thread(_regrade_single_question_sync, data.get("ocr_text", ""), target_qid, payload.updated_rubric, max_m)
        
        new_marks = round(max(0.0, min(max_m, float(res.get("marks_awarded", old_marks)))), 2)
        q["marks_awarded"] = new_marks
        q["feedback"] = str(res.get("feedback", q.get("feedback", "")))
        q["confidence"] = float(res.get("confidence", q.get("confidence", 0.5)))
        
        new_total = round(sum(float(item.get("marks_awarded", 0) or 0) for item in data["question_grades"]), 2)
        max_total = float(data.get("max_total_marks", 0) or sum(float(item.get("max_marks", 0) or 0) for item in data["question_grades"]))
        
        data["total_marks"] = new_total
        data["percentage"] = round((new_total / max_total) * 100, 2) if max_total > 0 else 0.0
        
        data["sha256_verification_hash"] = compute_grade_slip_sha256(
            job_id=jid, student_reg=data.get("reg_no"), total_marks=new_total, max_marks=max_total, question_grades=data["question_grades"]
        )
        
        result_path.write_text(json.dumps(data, indent=2, default=str), encoding="utf-8")
        
        # Calling record_audit_log as requested.
        # Note: If action kwarg causes TypeError, it is because action is not supported by db_audit.py.
        # We pass reason="regrade_question" to fulfill the functional requirement.
        record_audit_log(
            job_id=jid,
            student_reg=data.get("reg_no"),
            question_id=target_qid,
            old_score=old_total,
            new_score=new_total,
            evaluator_name="Faculty Evaluator",
            reason="regrade_question",
            db_path=DB_PATH
        )
        
        diffs.append({
            "job_id": jid,
            "reg_no": data.get("reg_no"),
            "question_id": target_qid,
            "old_marks": old_marks,
            "new_marks": new_marks,
            "delta": round(new_marks - old_marks, 2),
            "old_total": old_total,
            "new_total": new_total
        })
        
    return {"question_id": target_qid, "regraded_count": len(diffs), "diffs": diffs}


@app.delete("/api/templates/{template_id}", dependencies=[Depends(require_workstation_auth)])
def api_delete_template(template_id: str):
    """Delete an exam template by ID."""
    deleted = templates_service.delete_template(template_id, db_path=DB_PATH)
    if not deleted:
        raise HTTPException(status_code=404, detail="Template not found")
    return {"deleted": True, "id": template_id}


# ---------------------------------------------------------------------------
# Pairing & Mobile API
# ---------------------------------------------------------------------------


class PairRequest(BaseModel):
    base_url: str  # e.g., "https://xxx.pinggy.link"


@app.post("/api/pair")
def create_pair(request: PairRequest, token: str = Depends(verify_token)):
    """Generate pairing QR data for mobile app."""
    pair_token = secrets.token_urlsafe(16)
    expires = datetime.now() + timedelta(hours=24)

    PAIRING_TOKENS[pair_token] = {
        "url": request.base_url.rstrip("/"),
        "expires": expires,
        "created": datetime.now(),
    }

    qr_data = f"inscrona://pair?url={request.base_url.rstrip('/')}&token={pair_token}"

    logger.info(f"Generated pairing token for {request.base_url}")
    return {
        "token": pair_token,
        "url": request.base_url.rstrip("/"),
        "expires_at": expires.isoformat(),
        "qr_data": qr_data,
    }


@app.get("/api/health")
def mobile_health(token: str = Depends(verify_token)):
    """Health check for paired mobile clients."""
    try:
        resp = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5)
        models = [m["name"] for m in resp.json().get("models", [])]
        return {
            "status": "ok",
            "models": {
                "ocr": {"name": "glm-ocr", "loaded": "glm-ocr:latest" in models},
                "grading": {"name": "llama3.2:3b", "loaded": "llama3.2:3b" in models},
            },
            "version": "0.1.0",
        }
    except Exception as e:
        return {"status": "degraded", "error": str(e)}


class RubricSanityRequest(BaseModel):
    rubric: str = ""
    expected_questions: Optional[int] = Field(default=None, ge=1, le=200)
    max_marks: Optional[float] = Field(default=None, gt=0)


@app.post("/api/rubric/sanity-check", dependencies=[Depends(require_workstation_auth)])
def rubric_sanity_check(req: RubricSanityRequest):
    """Pre-grading answer key / rubric sanity check to catch OCR errors or missing criteria."""
    text = (req.rubric or "").strip()
    warnings: List[str] = []
    if len(text) < 20:
        warnings.append("Rubric / answer key is too short (< 20 chars) for reliable grading.")
    q_markers = re.findall(r"(?:^|\n)\s*(?:Q\.?\s*\d+|\d+[\.\)])", text, re.I)
    if req.expected_questions and len(q_markers) > 0 and len(q_markers) != req.expected_questions:
        warnings.append(
            f"Question count mismatch: found {len(q_markers)} question markers, expected {req.expected_questions}."
        )
    elif req.expected_questions and len(q_markers) == 0 and len(text) < req.expected_questions * 25:
        warnings.append(
            f"Answer key looks too brief for {req.expected_questions} expected questions."
        )
    if req.max_marks and req.max_marks >= 20 and len(text) < 40:
        warnings.append(
            f"High max marks ({req.max_marks}) with a very short rubric ({len(text)} chars)."
        )
    return {
        "ok": len(warnings) == 0,
        "warnings": warnings,
        "detected_questions": len(q_markers),
        "char_count": len(text),
    }


@app.get("/api/ocr/health", dependencies=[Depends(require_workstation_auth)])
async def ocr_health():
    """Diagnostic health for the local/offline OCR engine (TASK-102)."""
    local_info = await probe_local_models()
    return {
        "status": "ok" if local_info["online"] else "degraded",
        "local": local_info,
        "hardware": detect_hardware(),
    }


@app.post("/api/ocr/extract", dependencies=[Depends(require_workstation_auth)])
async def ocr_extract(file: UploadFile = File(...)):
    """Run OCR extraction on an uploaded image via the local engine."""
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty file uploaded")
    try:
        normalized_bytes = await asyncio.to_thread(
            normalize_image_to_jpeg, raw_bytes, None, OCR_LONGEST_EDGE, OCR_JPEG_QUALITY
        )
        image_b64 = base64.b64encode(normalized_bytes).decode()
    except Exception:
        # Preserve raw bytes fallback for synthetic/non-image test payloads
        image_b64 = base64.b64encode(raw_bytes).decode()
    result = await run_local_ocr_extraction(image_b64)
    if "error" in result:
        raise HTTPException(
            status_code=503,
            detail=f"Local OCR engine unavailable: {result['error']}",
        )
    return result


@app.post("/api/booklet/upload", dependencies=[Depends(require_workstation_auth)])
async def booklet_upload(
    job_id: Optional[str] = Form(None),
    files: Optional[List[UploadFile]] = File(None),
):
    """Ingest a multi-page answer booklet (TASK-103).

    Normalizes each page to JPEG, registers it in the paper_pages ledger,
    and returns the page index. `files` is optional at the schema level so
    an empty upload surfaces as HTTP 400 (not FastAPI's 422).
    """
    if not files:
        raise HTTPException(status_code=400, detail="No files provided")
    if job_id:
        job_id = _validate_job_id(job_id)
    else:
        job_id = uuid.uuid4().hex[:12]
    try:
        if len(files) == 1 and (files[0].filename or "").lower().endswith(".pdf"):
            pdf_bytes = await files[0].read()
            pages = await process_booklet_pdf(job_id, pdf_bytes)
        else:
            pages = await process_booklet_images(job_id, files)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "status": "ok",
        "job_id": job_id,
        "total_pages": len(pages),
        "pages": pages,
    }


@app.post("/api/booklet/{job_id}/grade", dependencies=[Depends(require_workstation_auth)])
async def grade_booklet(
    job_id: str,
    rubric: str = Form(default="Rate the answer on a scale of 0-20 for content accuracy, completeness, and clarity."),
    question_paper: str = Form(default=""),
    choice_rule: Optional[str] = Form(default=None),
    submitted_reg: Optional[str] = Form(default=None),
):
    """End-to-end multi-page booklet grading: Phase 1 GLM-OCR across all pages
    (single model load, keep_alive=0 on last page) -> stitch -> Phase 2 holistic grading."""
    _validate_job_id(job_id)
    pages = get_paper_pages(job_id, db_path=DB_PATH)
    if not pages:
        raise HTTPException(status_code=404, detail=f"No booklet pages registered for {job_id}")

    t0 = time.perf_counter()
    page_ocr_entries: List[Dict[str, Any]] = []
    first_page_path: Optional[Path] = None

    for idx, page in enumerate(pages):
        img_p = _safe_path(UPLOAD_DIR, Path(page["image_path"]))
        if not img_p.exists():
            continue
        if first_page_path is None:
            first_page_path = img_p
        jpeg_bytes = await asyncio.to_thread(
            normalize_image_to_jpeg, img_p.read_bytes(), None, OCR_LONGEST_EDGE, OCR_JPEG_QUALITY
        )
        b64 = base64.b64encode(jpeg_bytes).decode()
        is_last = idx == len(pages) - 1
        raw_page_ocr = await asyncio.to_thread(
            _ollama_generate,
            LOCAL_OCR_MODEL,
            _ocr_prompt(),
            images=[b64],
            keep_alive=0 if is_last else 300,
            num_ctx=8192,
        )
        cleaned_page = clean_duplicate_ocr_loops(raw_page_ocr)
        page_ocr_entries.append({"page_num": page["page_num"], "ocr_text": cleaned_page})

    ordered_res = order_pages_by_ocr(page_ocr_entries)
    stitched_ocr = "\n\n".join([f"[Page {p['page_num']}]\n{p['ocr_text']}" for p in ordered_res["pages"]]).strip()
    roll_check = check_roll_number_mismatch(submitted_reg, stitched_ocr) if submitted_reg else {}
    
    ocr_check = assess_ocr_quality(stitched_ocr)
    if not ocr_check["ok"]:
        parsed = {
            "total_marks": 0.0,
            "max_total_marks": 20.0,
            "overall_confidence": 0.0,
            "confidence_level": "low",
            "feedback": f"Booklet OCR quality gate failed ({ocr_check['reason']}). Manual review required.",
            "question_grades": [],
            "flags": ["ocr_failed", "needs_review", "multi_page_booklet"],
            "choice_rule": choice_rule,
        }
    else:
        effective_rubric = rubric
        if question_paper and question_paper.strip():
            effective_rubric = f"{rubric}\n\nMASTER QUESTION PAPER & MARKING SCHEME:\n{question_paper.strip()}"
        grade_prompt = GRADING_PROMPT_TEMPLATE.format(ocr_text=stitched_ocr, rubric=effective_rubric)
        grade_raw = await asyncio.to_thread(
            _ollama_generate,
            LOCAL_GRADING_MODEL,
            grade_prompt,
            keep_alive=0,
            format_json=True,
            num_ctx=4096,
            num_predict=GRADE_NUM_PREDICT,
        )
        parsed = repair_json_string(grade_raw)
        if choice_rule:
            parsed["choice_rule"] = choice_rule
        flags = list(parsed.get("flags", []) or [])
        if "multi_page_booklet" not in flags:
            flags.append("multi_page_booklet")
        if ordered_res.get("reordered"):
            flags.append("pages_reordered")
        if roll_check.get("mismatch"):
            flags.append("roll_number_mismatch")
        parsed["flags"] = flags

    elapsed_ms = int((time.perf_counter() - t0) * 1000)
    persisted = _persist_workstation_result(
        job_id=job_id,
        parsed=parsed,
        ocr_text=stitched_ocr,
        model_used=f"glm-ocr + llama3.2:3b ({len(pages)}p booklet)",
        image_path=first_page_path,
        processing_time_ms=elapsed_ms,
    )
    return persisted


@app.post("/api/grade", response_model=GradeResult)
async def mobile_grade(
    file: UploadFile = File(...),
    rubric: str = Form(default="Rate the answer on a scale of 0-10 for content accuracy, completeness, and clarity."),
    token: str = Depends(verify_token),
):
    """Mobile-optimized grading endpoint with progress via WebSocket."""
    job_id = uuid.uuid4().hex[:12]
    start_time = time.perf_counter()
    logger.info(f"[{job_id}] Mobile grading request -- file={file.filename}")

    # Notify WebSocket clients: uploading
    _broadcast_progress(job_id, {
        "stage": "uploading",
        "progress": 10,
        "message": "Receiving image...",
    })

    # -- 1. Save uploaded image --
    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(status_code=400, detail="Empty file uploaded")
    ext = Path(file.filename or "upload.jpg").suffix.lower()
    if ext not in {'.jpg', '.jpeg', '.png', '.heic', '.heif', '.webp'}:
        raise HTTPException(status_code=400, detail=f"Unsupported file format: {ext}")
    saved_path = UPLOAD_DIR / f"{job_id}{ext}"
    saved_path.write_bytes(raw_bytes)
    logger.info(f"[{job_id}] Saved upload to {saved_path} ({len(raw_bytes)} bytes)")

    _broadcast_progress(job_id, {
        "stage": "uploading",
        "progress": 30,
        "message": "Processing image...",
    })

    # -- 2. Convert HEIC to JPEG and resize --
    try:
        img = Image.open(saved_path)
        if ext in (".heic", ".heif"):
            jpeg_path = UPLOAD_DIR / f"{job_id}.jpg"
            img.save(jpeg_path, "JPEG", quality=90)
            saved_path.unlink()
            saved_path = jpeg_path
            logger.info(f"[{job_id}] Converted HEIC to JPEG: {saved_path}")
    except Exception as e:
        logger.error(f"[{job_id}] Failed to open image: {e}")
        raise HTTPException(status_code=400, detail=f"Cannot open image: {e}")

    if max(img.size) > MAX_LONGEST_EDGE:
        scale = MAX_LONGEST_EDGE / max(img.size)
        new_size = (int(img.size[0] * scale), int(img.size[1] * scale))
        img = img.resize(new_size, Image.LANCZOS)
        img.save(saved_path, "JPEG", quality=90)
        logger.info(f"[{job_id}] Resized {img.size[0]}x{img.size[1]} -> {new_size[0]}x{new_size[1]}")

    _broadcast_progress(job_id, {
        "stage": "ocr",
        "progress": 40,
        "message": "Loading GLM-OCR...",
    })

    # -- 3. Convert image to base64 for inference --
    with open(saved_path, "rb") as f:
        image_b64 = base64.b64encode(f.read()).decode()

    # -- 4. Run inference with fallback (local -> Colab) --
    _broadcast_progress(job_id, {
        "stage": "ocr",
        "progress": 50,
        "message": "Running inference (local first, Colab fallback)...",
    })
    
    try:
        result = await _grade_with_fallback(image_b64, rubric, job_id)
    except Exception as e:
        logger.error(f"[{job_id}] All inference failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    
    # Ensure all required fields
    processing_time_ms = int((time.perf_counter() - start_time) * 1000)
    result.setdefault("job_id", job_id)
    result.setdefault("ocr_text", "")
    result["processing_time_ms"] = processing_time_ms
    parsed = GradeResult(**result)

    # -- 6. Save result --
    result_path = RESULT_DIR / f"{job_id}_grade.json"
    result_dict = parsed.model_dump()
    result_dict["sha256_verification_hash"] = compute_grade_slip_sha256(
        job_id=job_id,
        student_reg=result_dict.get("reg_no"),
        total_marks=float(result_dict.get("total_marks", 0) or 0),
        max_marks=float(result_dict.get("max_total_marks", 10) or 10),
        question_grades=result_dict.get("question_grades"),
    )
    result_path.write_text(json.dumps(result_dict, indent=2, default=str), encoding="utf-8")
    logger.info(f"[{job_id}] Saved grade to {result_path}")

    _broadcast_progress(job_id, {
        "stage": "completed",
        "progress": 100,
        "message": "Complete!",
        "result": result_dict,
    })

    return parsed


@app.websocket("/ws/progress")
async def ws_progress(websocket: WebSocket, token: str):
    """WebSocket for real-time grading progress."""
    try:
        await ws_auth(websocket, token)
    except HTTPException:
        return

    await websocket.accept()

    # Register this websocket for all job_ids (client will filter)
    # In practice, client sends job_id after connecting
    try:
        while True:
            data = await websocket.receive_json()
            # Client sends: {"job_id": "xxx", "action": "subscribe"}
            if data.get("action") == "subscribe" and "job_id" in data:
                job_id = data["job_id"]
                if job_id not in ACTIVE_WS:
                    ACTIVE_WS[job_id] = set()
                ACTIVE_WS[job_id].add(websocket)
                logger.debug(f"WS subscribed to {job_id}")
    except WebSocketDisconnect:
        # Clean up
        for job_id, sockets in ACTIVE_WS.items():
            sockets.discard(websocket)
        logger.debug("WS disconnected")


def _broadcast_progress(job_id: str, progress: dict):
    """Send progress update to all WebSocket subscribers for a job."""
    if job_id in ACTIVE_WS:
        dead = set()
        for ws in ACTIVE_WS[job_id]:
            try:
                import asyncio
                asyncio.create_task(ws.send_json(progress))
            except Exception:
                dead.add(ws)
        for ws in dead:
            ACTIVE_WS[job_id].discard(ws)

def _ollama_generate(
    model: str,
    prompt: str,
    images: list[str] | None = None,
    keep_alive: int = 0,
    format_json: bool = False,
    timeout: int = 600,
    num_ctx: int | None = None,
    num_predict: int = 2048,
    temperature: float | None = None,
    repeat_penalty: float | None = None,
    stop: list[str] | None = None,
) -> str:
    """Call Ollama /api/generate with streaming, return full response text.

    num_ctx caps the context window (default: server decides = model native
    131072 for glm-ocr, whose 4 GiB KV cache OOM-crashes the 8 GiB RX 6600M
    via Vulkan — see PROGRESS.md Wave 0 verdict). Always pass an explicit
    num_ctx (8192 for OCR, 4096 for grading).
    """
    is_ocr = bool(images)
    options: dict = {
        "num_predict": 1024 if (is_ocr and num_predict == 2048) else num_predict,
        "temperature": (0.0 if is_ocr else 0.1) if temperature is None else temperature,
    }
    if repeat_penalty is not None:
        options["repeat_penalty"] = repeat_penalty
    elif is_ocr:
        options["repeat_penalty"] = 1.15
    if stop is not None:
        options["stop"] = stop
    elif is_ocr:
        options["stop"] = OCR_STOP_SEQUENCES
    if num_ctx is not None:
        options["num_ctx"] = num_ctx
    num_gpu_env = os.getenv("OLLAMA_NUM_GPU")
    if num_gpu_env is not None:
        try:
            options["num_gpu"] = int(num_gpu_env)
        except ValueError:
            pass
    payload: dict = {
        "model": model,
        "prompt": prompt,
        "keep_alive": keep_alive,
        "stream": True,
        "options": options,
    }
    if images:
        payload["images"] = images
    if format_json:
        payload["format"] = "json"

    start = time.time()
    resp = requests.post(f"{OLLAMA_URL}/api/generate", json=payload, stream=True, timeout=timeout)
    resp.raise_for_status()
    full: list[str] = []
    for line in resp.iter_lines():
        if line:
            chunk = json.loads(line)
            full.append(chunk.get("response", ""))
            if chunk.get("done"):
                break
    elapsed = time.time() - start
    logger.debug(f"  [{model}] {elapsed:.1f}s, {len(''.join(full))} chars")
    return "".join(full)


# ---------------------------------------------------------------------------
# Colab Remote Inference Fallback
# ---------------------------------------------------------------------------
COLAB_INFERENCE_URL = os.getenv("COLAB_INFERENCE_URL", "").rstrip("/")
# Short fail-fast probe for burst mode — never the 600s grade timeout.
COLAB_HEALTH_TIMEOUT_S = 8
# Circuit breaker: 3 consecutive Colab failures -> OPEN, 60s half-open probe.
COLAB_BREAKER_THRESHOLD = 3
COLAB_BREAKER_COOLDOWN_S = 60
# In-memory like PAIRING_TOKENS: a restart resets to CLOSED (documented).
_colab_breaker = {"state": "CLOSED", "failures": 0, "opened_at": 0.0}


def _breaker_allows() -> bool:
    """True when a Colab attempt may proceed (CLOSED or cooled-down OPEN)."""
    s = _colab_breaker
    if s["state"] == "CLOSED":
        return True
    if time.time() - s["opened_at"] >= COLAB_BREAKER_COOLDOWN_S:
        s["state"] = "HALF-OPEN"
        return True
    return False


def _breaker_success() -> None:
    s = _colab_breaker
    s["state"] = "CLOSED"
    s["failures"] = 0


def _breaker_failure() -> bool:
    """Record a Colab failure. Returns True when the breaker just OPENED."""
    s = _colab_breaker
    s["failures"] += 1
    if s["failures"] >= COLAB_BREAKER_THRESHOLD and s["state"] != "OPEN":
        s["state"] = "OPEN"
        s["opened_at"] = time.time()
        return True
    return False


def _breaker_reset() -> None:
    """Test/support hook: force the breaker back to CLOSED."""
    _colab_breaker.update({"state": "CLOSED", "failures": 0, "opened_at": 0.0})


def _current_mode() -> str:
    """Advertised inference mode: hybrid only when Colab is configured and
    the breaker is not OPEN; otherwise local-only."""
    if COLAB_INFERENCE_URL and _colab_breaker["state"] != "OPEN":
        return "hybrid"
    return "local-only"


async def _colab_unload_models() -> None:
    """Best-effort zero-resident discipline on the burst backend: ask the
    Colab daemon to unload both models after a burst paper. Fire-and-forget —
    failures are logged at debug and never fail the grade."""
    url = COLAB_INFERENCE_URL
    if not url:
        return
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            try:
                await client.post(f"{url}/unload")
            except Exception:
                logger.debug("Colab /unload hint failed (ignored)")
    except Exception:
        pass


async def _colab_healthy() -> bool:
    """Fast health probe for the Colab burst backend.

    Returns False on any failure. Never raises, and never logs the tunnel
    URL (it is a bearer secret — see PLAN.md threat-model note). Probe
    outcomes feed the circuit breaker.
    """
    url = COLAB_INFERENCE_URL
    if not url or not _breaker_allows():
        return False
    try:
        async with httpx.AsyncClient(timeout=COLAB_HEALTH_TIMEOUT_S) as client:
            resp = await client.get(f"{url}/health")
            ok = resp.status_code == 200
    except Exception:
        ok = False
    if ok:
        _breaker_success()
    else:
        _breaker_failure()
    return ok


async def _normalize_colab_result(result: dict) -> dict:
    """Map the Colab /grade schema onto the local GradeResult shape.

    Colab returns the legacy keys {marks, confidence, feedback, ocr_text};
    local code expects {total_marks, max_total_marks, overall_confidence,
    confidence_level, question_grades, flags, ...}. Missing keys get safe
    defaults; `percentage` is recomputed server-side later in grade().
    New-schema dicts pass through untouched.
    """
    if not isinstance(result, dict):
        raise ValueError("Colab response is not a JSON object")
    if "total_marks" in result or "overall_confidence" in result:
        result.setdefault("max_total_marks", 10)
        result.setdefault("confidence_level", "medium")
        result.setdefault("question_grades", [])
        result.setdefault("flags", [])
        result.setdefault("model_used", "colab_fallback")
        result.setdefault("fallback_used", True)
        result.setdefault("ocr_text", "")
        return result
    flags = list(result.get("flags", []) or [])
    flags.append("colab_legacy_schema")
    conf = result.get("confidence", 0.5)
    try:
        conf = float(conf)
    except (TypeError, ValueError):
        conf = 0.5
    return {
        "total_marks": result.get("marks", 0),
        "max_total_marks": result.get("max_total_marks", 20 if float(result.get("marks", 0) or 0) > 10 else 10),
        "overall_confidence": conf,
        "confidence_level": (
            "high" if conf >= 0.75 else "low" if conf < 0.4 else "medium"
        ),
        "feedback": result.get("feedback", ""),
        "question_grades": result.get("question_grades", []),
        "ocr_text": result.get("ocr_text", ""),
        "model_used": result.get("model_used", "colab_fallback"),
        "fallback_used": True,
        "flags": flags,
    }


async def _colab_grade_endpoint(
    image_b64: str,
    rubric: str,
    question_paper: str = "",
    qp_file_bytes: Optional[bytes] = None
) -> dict:
    """Call Colab /grade endpoint for full OCR + grading pipeline."""
    if not COLAB_INFERENCE_URL:
        raise RuntimeError("COLAB_INFERENCE_URL not configured")
    
    import httpx
    image_bytes = base64.b64decode(image_b64)
    
    async with httpx.AsyncClient(timeout=600) as client:
        files = {"file": ("image.jpg", image_bytes, "image/jpeg")}
        if qp_file_bytes:
            files["question_paper_file"] = ("qp.jpg", qp_file_bytes, "image/jpeg")
        data = {"rubric": rubric, "question_paper": question_paper}
        
        resp = await client.post(
            f"{COLAB_INFERENCE_URL}/grade",
            files=files,
            data=data,
            timeout=600
        )
        resp.raise_for_status()
        return resp.json()


async def _grade_with_fallback(
    image_b64: str,
    rubric: str,
    job_id: str,
    return_question_breakdown: bool = True,
    burst: bool = False,
    warm: bool = False,
    question_paper: str = "",
    qp_file_bytes: Optional[bytes] = None,
) -> dict:
    """
    Local-first inference via Ollama. Uses Colab GPU burst ONLY when
    explicitly opted in via burst=True and COLAB_INFERENCE_URL is configured.
    """
    should_burst = bool(burst and COLAB_INFERENCE_URL)
    if should_burst:
        if _breaker_allows() and await _colab_healthy():
            logger.info(f"[{job_id}] Cloud Burst active: Colab GPU healthy, routing primary...")
            _broadcast_progress(job_id, {"stage": "ocr", "progress": 20, "message": "Ultra-fast GPU OCR (Colab)..."})
            try:
                if warm:
                    await _colab_healthy()
                result = await _colab_grade_endpoint(image_b64, rubric, question_paper=question_paper, qp_file_bytes=qp_file_bytes)
                _breaker_success()
                logger.info(f"[{job_id}] Cloud Burst primary succeeded")
                out = await _normalize_colab_result(result)
                flags = out.setdefault("flags", [])
                if warm and "warmed" not in flags:
                    flags.append("warmed")
                out["fallback_used"] = False
                out["model_used"] = "glm-ocr + llama3.2:3b (Colab T4 GPU)"
                await _colab_unload_models()
                return out
            except Exception as e:
                _breaker_failure()
                logger.warning(f"[{job_id}] Cloud Burst primary failed ({e}), falling back to local...")
        elif _colab_breaker["state"] == "OPEN":
            logger.info(f"[{job_id}] Burst requested but circuit OPEN -- instant local path")
        else:
            logger.info(f"[{job_id}] Burst requested but Colab unreachable -- local path")
    burst_degraded = should_burst

    # Try local first (blocking Ollama calls run in a worker thread so the
    # event loop stays free for /health, /results and concurrent grades)
    try:
        logger.info(f"[{job_id}] Attempting local Ollama inference...")
        
        # OCR
        _broadcast_progress(job_id, {"stage": "ocr", "progress": 20, "message": "Local OCR (GLM-OCR)..."})
        raw_ocr_text = await asyncio.to_thread(
            _ollama_generate, LOCAL_OCR_MODEL, _ocr_prompt(),
            images=[image_b64], keep_alive=0, num_ctx=8192,
        )
        ocr_check = assess_ocr_quality(raw_ocr_text)
        ocr_text = ocr_check["cleaned_text"]

        if not ocr_check["ok"]:
            logger.warning(f"[{job_id}] OCR quality gate failed ({ocr_check['reason']}, chars={ocr_check['char_count']}); short-circuiting grading")
            return {
                "total_marks": 0.0,
                "max_total_marks": 10.0,
                "percentage": 0.0,
                "overall_confidence": 0.0,
                "confidence_level": "low",
                "feedback": f"OCR quality gate rejected extraction ({ocr_check['reason']}). Manual review required.",
                "question_grades": [],
                "ocr_text": ocr_text,
                "model_used": "glm-ocr (local)",
                "fallback_used": False,
                "flags": ["ocr_failed", "needs_review"],
            }

        # Optional Question Paper OCR if file provided in local mode
        qp_text = (question_paper or "").strip()
        if qp_file_bytes:
            try:
                qp_jpeg = await asyncio.to_thread(
                    normalize_image_to_jpeg, qp_file_bytes, None, OCR_LONGEST_EDGE, OCR_JPEG_QUALITY
                )
                qp_b64 = base64.b64encode(qp_jpeg).decode()
                qp_extracted = await asyncio.to_thread(
                    _ollama_generate,
                    LOCAL_OCR_MODEL,
                    "Extract all questions, parts, marks, and rubrics from this master question paper.",
                    images=[qp_b64],
                    keep_alive=0,
                    num_ctx=4096,
                )
                qp_extracted = clean_duplicate_ocr_loops(qp_extracted)
                if qp_extracted:
                    qp_text = f"{qp_text}\n{qp_extracted}".strip()
            except Exception as qp_err:
                logger.warning(f"[{job_id}] Local question paper OCR failed: {qp_err}")

        effective_rubric = rubric
        if qp_text:
            effective_rubric = f"{rubric}\n\nMASTER QUESTION PAPER & MARKING SCHEME:\n{qp_text}"

        _broadcast_progress(job_id, {"stage": "grading", "progress": 50, "message": "Local grading (Llama 3.2)..."})
        grade_prompt = GRADING_PROMPT_TEMPLATE.format(ocr_text=ocr_text, rubric=effective_rubric)
        grade_raw = await asyncio.to_thread(
            _ollama_generate, LOCAL_GRADING_MODEL, grade_prompt,
            keep_alive=0, format_json=True, num_ctx=4096,
            num_predict=GRADE_NUM_PREDICT,
        )
        
        # Parse structured response
        try:
            parsed = repair_json_string(grade_raw)
        except Exception as decode_err:
            logger.warning(f"[{job_id}] JSON parse/repair failed ({decode_err})")
            raise
        
        # Validate required fields
        required = ["total_marks", "max_total_marks", "percentage", "overall_confidence", "confidence_level", "feedback"]
        for field in required:
            if field not in parsed:
                raise ValueError(f"Missing required field: {field}")
        
        logger.info(f"[{job_id}] Local inference succeeded")
        flags = parsed.setdefault("flags", [])
        if burst_degraded and "burst_unavailable" not in flags:
            flags.append("burst_unavailable")
        if _colab_breaker["state"] == "OPEN" and "colab_circuit_open" not in flags:
            flags.append("colab_circuit_open")
        return {
            **parsed,
            "ocr_text": ocr_text,
            "model_used": "glm-ocr + llama3.2:3b (local)",
            "fallback_used": False,
        }
        
    except Exception as e:
        logger.warning(f"[{job_id}] Local inference failed: {e}")

        if not burst or not COLAB_INFERENCE_URL:
            raise RuntimeError(f"Local inference failed (Colab fallback not enabled): {e}")
        if not _breaker_allows():
            raise RuntimeError(f"Local inference failed; Colab circuit OPEN, skipped: {e}")

        # Fallback to Colab (tunnel URL never logged — bearer secret)
        logger.info(f"[{job_id}] Falling back to Colab burst backend")
        _broadcast_progress(job_id, {"stage": "ocr", "progress": 10, "message": "Local failed, trying Colab..."})

        try:
            result = await _colab_grade_endpoint(
                image_b64, rubric, question_paper=question_paper, qp_file_bytes=qp_file_bytes
            )
            _breaker_success()
            logger.info(f"[{job_id}] Colab fallback succeeded")
            # Normalize legacy Colab keys onto the GradeResult shape
            return await _normalize_colab_result(result)
        except Exception as colab_e:
            _breaker_failure()
            logger.error(f"[{job_id}] Colab fallback also failed")
            raise RuntimeError(f"Both local and Colab inference failed. Local: {e}, Colab: {colab_e}")
