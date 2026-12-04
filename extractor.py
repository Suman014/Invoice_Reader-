"""Invoice extraction via Gemini.

This is the *only* module that talks to an AI provider. Everything else (UI, trust
checks) is provider-agnostic, so if the council required an on-prem / UK-hosted model
for privacy reasons, only this file would change.

Resilience: Gemini (like any hosted model) occasionally returns 503 "overloaded" or
429 "rate limited". We retry with exponential backoff, and if a whole model stays
unavailable we fall back to the next model in MODELS. A clerk never sees a raw 503.
"""
from __future__ import annotations

import time

from google import genai
from google.genai import types

from schema import InvoiceData

# Tried in order. 'lite' is first because it is fast and currently the most available;
# the heavier models are fallbacks for when lite struggles on a hard scan.
MODELS = ["gemini-flash-lite-latest", "gemini-flash-latest", "gemini-3.5-flash"]

MAX_ATTEMPTS_PER_MODEL = 2          # retries for transient errors on one model
BACKOFF_BASE_SECONDS = 1.0          # 1s, 2s
REQUEST_TIMEOUT_MS = 30000          # fail fast instead of hanging when a model is slow

# Status codes worth retrying (transient) vs. switching model.
_RETRY_CODES = (429, 500, 503)      # rate limit / server error / overloaded
_SWITCH_CODES = (404,)              # model not available -> try next model

# Supported upload types -> MIME we send to Gemini. Gemini reads PDFs and image scans
# natively, so no OCR / PDF-to-image step is needed.
SUPPORTED_MIME = {
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "webp": "image/webp",
}

PROMPT = """You are helping a city council clerk read a supplier invoice.
Extract the fields defined by the response schema from the attached document.

Rules:
- Transcribe values EXACTLY as printed. Do not reformat dates or numbers, do not
  invent currency symbols, do not "clean up" vendor names.
- If a field is not present or you cannot read it, leave it null. Never guess a value
  just to fill the field.
- For numbers, return digits only (e.g. 1234.50), not currency symbols or commas.
- List every line item you can see, even partial ones.
- Be strict about `low_confidence_fields`: if a scan is blurry, a digit is ambiguous,
  or you are inferring rather than reading, list that field. The clerk relies on this
  to decide what a human must double-check. Honesty here matters more than completeness.
- For `field_evidence`, give the page and a short VERBATIM snippet of the exact text you
  read each important value from. Copy the characters as printed — do NOT normalise or
  correct them. This lets an independent check confirm your reading. Never invent a snippet;
  if you cannot point to specific text, omit that field's evidence.
"""


class ExtractionError(RuntimeError):
    pass


def _status_code(exc: Exception) -> int | None:
    """Best-effort extraction of an HTTP status code from a genai error."""
    for attr in ("status_code", "code"):
        val = getattr(exc, attr, None)
        if isinstance(val, int):
            return val
    # Fall back to parsing the string, e.g. "503 UNAVAILABLE ...".
    head = str(exc).strip().split(" ", 1)[0]
    return int(head) if head.isdigit() else None


def _config() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=InvoiceData,
        temperature=0,  # deterministic: same invoice -> same reading
    )


def extract_invoice(file_bytes: bytes, filename: str, api_key: str) -> InvoiceData:
    """Send one invoice file to Gemini and return structured data.

    Retries transient failures and falls back across models before giving up.
    """
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    mime = SUPPORTED_MIME.get(ext)
    if mime is None:
        raise ExtractionError(
            f"Unsupported file type '.{ext}'. Upload a PDF, PNG, JPG or WEBP."
        )

    client = genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS),
    )
    part = types.Part.from_bytes(data=file_bytes, mime_type=mime)
    last_error: Exception | None = None

    for model in MODELS:
        for attempt in range(MAX_ATTEMPTS_PER_MODEL):
            try:
                response = client.models.generate_content(
                    model=model, contents=[part, PROMPT], config=_config()
                )
                return _parse(response)
            except Exception as e:  # noqa: BLE001 - we classify below
                last_error = e
                code = _status_code(e)
                # code is None for timeouts / network blips -> treat as transient.
                transient = code in _RETRY_CODES or code is None
                if code in _SWITCH_CODES:
                    break  # model gone -> stop retrying it, try next model
                if transient and attempt < MAX_ATTEMPTS_PER_MODEL - 1:
                    time.sleep(BACKOFF_BASE_SECONDS * (2 ** attempt))
                    continue
                if transient:
                    break  # exhausted retries on this model -> try next model
                # Known non-retryable (e.g. 400 bad request, 401/403 auth) -> fail now.
                raise ExtractionError(_friendly(e, code)) from e

    raise ExtractionError(_friendly(last_error, _status_code(last_error) if last_error else None))


def _friendly(exc: Exception | None, code: int | None) -> str:
    if code in _RETRY_CODES or code is None:
        return (
            "The AI service is busy or slow right now (it's a free, shared service) "
            "and we tried several models. Please wait a few seconds and press "
            "“Read this invoice” again."
        )
    if code in (401, 403):
        return "The API key was rejected. Check GEMINI_API_KEY is set correctly."
    return f"Gemini request failed: {exc}"


def _parse(response) -> InvoiceData:
    data = response.parsed
    if isinstance(data, InvoiceData):
        return data
    if getattr(response, "text", None):
        try:
            return InvoiceData.model_validate_json(response.text)
        except Exception as e:  # noqa: BLE001
            raise ExtractionError(f"Could not parse model output: {e}") from e
    raise ExtractionError("Model returned no usable output.")
