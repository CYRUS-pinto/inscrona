"""local_ocr.py — Local/offline OCR adapter for Inscrona (TASK-102).

Thin, local-first wrapper around an Ollama-compatible endpoint
(Ollama / vLLM) exposing GLM-OCR / MiniCPM-V style vision models.

Design notes (per .agents/rules/python-fastapi.md):
- All network I/O uses httpx.AsyncClient — never blocks async routes.
- Failures are isolated into structured dicts; nothing here raises on
  transport errors, so a dead Ollama daemon can never crash the server
  or block Colab burst mode.
"""

import os
import time
from typing import Any, Dict, List, Optional

import httpx

LOCAL_OCR_HOST = os.getenv("LOCAL_OCR_HOST", "http://127.0.0.1:11434")
LOCAL_OCR_MODEL = os.getenv("LOCAL_OCR_MODEL", "glm-ocr")

DEFAULT_OCR_PROMPT = (
    "Read all text in this image. "
    "Output every line of text preserving handwriting and formulas."
)

# Vision-capable fallback, tried once when LOCAL_OCR_MODEL is absent.
FALLBACK_VISION_MODEL = "llama3.2-vision"

# Generous ceiling: CPU-side GLM-OCR on a full page can take minutes.
GENERATE_TIMEOUT_S = 300.0
PROBE_TIMEOUT_S = 3.0
# Explicit num_ctx cap prevents 4 GiB KV-cache OOM on 8 GiB GPUs (e.g., RX 6600M).
LOCAL_OCR_NUM_CTX = int(os.getenv("LOCAL_OCR_NUM_CTX", "8192"))
LOCAL_OCR_NUM_PREDICT = int(os.getenv("LOCAL_OCR_NUM_PREDICT", "1024"))
LOCAL_OCR_STOP_SEQUENCES = ["```\n```", "\n\n\n\n", "```\n\n```", "<|endoftext|>"]


def _model_names(tags_payload: Any) -> List[str]:
    """Extract model name strings from an /api/tags payload."""
    if not isinstance(tags_payload, dict):
        return []
    models = tags_payload.get("models", [])
    names: List[str] = []
    for m in models:
        if isinstance(m, dict) and m.get("name"):
            names.append(str(m["name"]))
        elif isinstance(m, str):
            names.append(m)
    return names


async def probe_local_models() -> Dict[str, Any]:
    """Probe the local Ollama daemon for availability and models.

    Returns {"online": bool, "models": list[str], "has_glm_ocr": bool}.
    Never raises on transport errors — offline daemons report
    {"online": False, "models": [], "has_glm_ocr": False}.
    """
    try:
        async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_S) as client:
            resp = await client.get(f"{LOCAL_OCR_HOST}/api/tags")
            resp.raise_for_status()
            names = _model_names(resp.json())
    except httpx.RequestError:
        return {"online": False, "models": [], "has_glm_ocr": False}
    except Exception:
        # Defensive: malformed payloads / decode errors also mean "no usable engine".
        return {"online": False, "models": [], "has_glm_ocr": False}
    return {
        "online": True,
        "models": names,
        "has_glm_ocr": any("glm-ocr" in name for name in names),
    }


async def _post_generate(
    image_b64: str, prompt: str, model: str
) -> Dict[str, Any]:
    """Single POST to /api/generate. Returns parsed JSON or {"_error": str}."""
    try:
        async with httpx.AsyncClient(timeout=GENERATE_TIMEOUT_S) as client:
            resp = await client.post(
                f"{LOCAL_OCR_HOST}/api/generate",
                json={
                    "model": model,
                    "prompt": prompt,
                    "images": [image_b64],
                    "stream": False,
                    "keep_alive": 0,
                    "options": {
                        "num_ctx": LOCAL_OCR_NUM_CTX,
                        "temperature": 0.0,
                        "repeat_penalty": 1.15,
                        "num_predict": LOCAL_OCR_NUM_PREDICT,
                        "stop": LOCAL_OCR_STOP_SEQUENCES,
                    },
                },
            )
            if resp.status_code == 404:
                return {"_error": "model_not_found"}
            resp.raise_for_status()
            data = resp.json()
    except httpx.RequestError as exc:
        return {"_error": f"request_failed: {type(exc).__name__}"}
    except Exception as exc:  # defensive: decode errors, etc.
        return {"_error": f"unexpected: {type(exc).__name__}"}
    if not isinstance(data, dict):
        return {"_error": "bad_response"}
    return data


async def run_local_ocr_extraction(
    image_b64: str, prompt: str = ""
) -> Dict[str, Any]:
    """Run OCR against the local engine.

    Returns {"raw_text": str, "model": str, "latency_ms": float} on success.
    If LOCAL_OCR_MODEL is absent on the daemon, retries once with the
    vision fallback model; otherwise returns a structured error dict
    {"raw_text": "", "model": ..., "latency_ms": ..., "error": str}.
    """
    text_prompt = prompt or DEFAULT_OCR_PROMPT
    start = time.perf_counter()

    data = await _post_generate(image_b64, text_prompt, LOCAL_OCR_MODEL)
    used_model = LOCAL_OCR_MODEL
    if data.get("_error") == "model_not_found":
        data = await _post_generate(image_b64, text_prompt, FALLBACK_VISION_MODEL)
        used_model = FALLBACK_VISION_MODEL

    latency_ms = round((time.perf_counter() - start) * 1000, 1)
    if "_error" in data:
        return {
            "raw_text": "",
            "model": used_model,
            "latency_ms": latency_ms,
            "error": data["_error"],
        }
    return {
        "raw_text": str(data.get("response", "")),
        "model": used_model,
        "latency_ms": latency_ms,
    }
