"""Independent, no-AI verification of Gemini's extraction.

Principle: Gemini READS the invoice; this module CHECKS that reading against the
document's OWN evidence (embedded PDF text) and against character-confusion patterns.
It never silently changes a value — it assigns a status and, only where the document's
text supports it, offers an alternative for a human to confirm.

Scope (approved): PyMuPDF embedded text for digital PDFs. For scans/images there is no
independent text layer, so we fall back to arithmetic corroboration + the AI's own
honesty signal, and we are explicit that such fields are not independently verified.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import List, Optional

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None

from schema import InvoiceData

# --- verification statuses (the four the spec requires) --------------------
VERIFIED = "VERIFIED"
NEEDS_REVIEW = "NEEDS REVIEW"
FAILED = "FAILED"
NOT_AVAILABLE = "NOT AVAILABLE"

# Symmetric character-confusion pairs commonly seen in OCR / AI misreads.
_CONFUSIONS = {
    "3": "8", "8": "3", "6": "9", "9": "6", "0": "O", "O": "0",
    "1": "I", "I": "1", "5": "S", "S": "5", "2": "Z", "Z": "2",
}

IMPORTANT_FIELDS = [
    "vendor_name", "invoice_number", "invoice_date", "due_date",
    "currency", "subtotal", "tax", "total",
]
_NUMERIC = {"subtotal", "tax", "total"}
# High misread-risk identity fields where a scan with no text must be reviewed.
_HIGH_RISK_TEXT = {"invoice_number", "invoice_date"}


@dataclass
class FieldVerification:
    field: str
    extracted_value: Optional[str]
    status: str
    reason: str = ""
    evidence_page: Optional[int] = None       # from the AI's claim (cross-checked)
    evidence_snippet: Optional[str] = None
    alternatives: List[str] = field(default_factory=list)

    @property
    def needs_human(self) -> bool:
        return self.status in (NEEDS_REVIEW, FAILED)


@dataclass
class VerificationReport:
    method: str
    has_independent_text: bool
    fields: List[FieldVerification] = field(default_factory=list)

    def by_name(self, name: str) -> Optional[FieldVerification]:
        return next((f for f in self.fields if f.field == name), None)


# --- independent text extraction -------------------------------------------
def extract_pdf_text(file_bytes: bytes, mime: str) -> Optional[List[str]]:
    """Return per-page embedded text for a *digital* PDF, else None.

    None means "no independent text available" — an image, a scanned PDF with no text
    layer, or PyMuPDF unavailable. We never OCR here (approved scope).
    """
    if fitz is None or mime != "application/pdf":
        return None
    try:
        doc = fitz.open(stream=file_bytes, filetype="pdf")
    except Exception:
        return None
    try:
        pages = [page.get_text("text") for page in doc]
    finally:
        doc.close()
    if len("".join(pages).strip()) < 10:  # effectively no text layer => scanned
        return None
    return pages


# --- normalisation & matching ----------------------------------------------
def _norm_alnum(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _norm_money_text(s: str) -> str:
    # Drop thousands separators, spaces and currency symbols; keep digits and dots.
    return re.sub(r"[,\s£$€₹]", "", s)


def _num_forms(value: float) -> List[str]:
    forms = {f"{value:.2f}", repr(value)}
    if value == int(value):
        forms.add(str(int(value)))
    return list(forms)


def _find_number(value: float, pages: List[str]) -> Optional[int]:
    """Return 1-based page where the number appears (boundary-aware), else None."""
    forms = _num_forms(value)
    for i, page in enumerate(pages):
        norm = _norm_money_text(page)
        for f in forms:
            if re.search(rf"(?<!\d){re.escape(f)}(?!\d)", norm):
                return i + 1
    return None


def _find_text(value: str, pages: List[str]) -> Optional[int]:
    v = _norm_alnum(value)
    if not v:
        return None
    for i, page in enumerate(pages):
        if v in _norm_alnum(page):
            return i + 1
    return None


def _confusion_alternatives(s: str) -> List[str]:
    """One-character confusion substitutions (e.g. 80691 -> 30691)."""
    alts = set()
    chars = list(s)
    for i, c in enumerate(chars):
        if c in _CONFUSIONS:
            swapped = chars.copy()
            swapped[i] = _CONFUSIONS[c]
            alts.add("".join(swapped))
    return list(alts)


def _decimal_alternatives(s: str) -> List[str]:
    """Misplaced / missing decimal point variants for a numeric string."""
    digits = re.sub(r"[^\d]", "", s)
    vs = set()
    if len(digits) >= 3:
        vs.add(f"{digits[:-2]}.{digits[-2:]}")
    if len(digits) >= 2:
        vs.add(f"{digits[:-1]}.{digits[-1:]}")
    if "." in s:
        vs.add(s.replace(".", ""))
    return [v for v in vs if v != s]


# --- the engine -------------------------------------------------------------
def _arithmetic_ok(field_name: str, data: InvoiceData) -> bool:
    """Does this numeric field participate in a relationship that reconciles?
    Used only for scans (no independent text) as weak corroboration."""
    items = [li.amount for li in data.line_items if li.amount is not None]
    items_sum = round(sum(items), 2) if items else None
    if field_name == "subtotal" and items_sum is not None and data.subtotal is not None:
        return abs(items_sum - data.subtotal) <= 0.02
    if field_name in ("subtotal", "tax", "total") and data.total is not None:
        base = data.subtotal if data.subtotal is not None else items_sum
        if base is not None:
            return abs(round(base + (data.tax or 0.0), 2) - data.total) <= 0.02
    return False


def _verify_one(field_name, value, pages, has_text, evidence, data) -> FieldVerification:
    page = evidence.page if evidence else None
    snippet = evidence.snippet if evidence else None

    if value in (None, "", []):
        return FieldVerification(field_name, None, NOT_AVAILABLE,
                                 "Not present / could not be read.", page, snippet)

    sval = str(value)
    is_number = field_name in _NUMERIC

    if has_text:
        found = _find_number(float(value), pages) if is_number else _find_text(sval, pages)
        if found:
            return FieldVerification(field_name, sval, VERIFIED,
                                     "Matches the document's own embedded text.", found, snippet)
        # Not found as read — see if a confusion/decimal variant IS in the text.
        candidates = _confusion_alternatives(sval)
        if is_number:
            candidates += _decimal_alternatives(sval)
        hits = []
        for alt in candidates:
            norm = re.sub(r"[^\d.\-]", "", alt)
            ap = (_find_number(float(norm), pages) if is_number and norm
                  else _find_text(alt, pages))
            if ap:
                hits.append(alt)
        if hits:
            return FieldVerification(field_name, sval, FAILED,
                f"The document's text shows '{hits[0]}', not '{sval}' — a likely misread.",
                page, snippet, alternatives=sorted(set(hits)))
        return FieldVerification(field_name, sval, NEEDS_REVIEW,
            "Not found in the document's embedded text — verify by eye.", page, snippet)

    # No independent text (scan / image).
    if field_name in data.low_confidence_fields:
        return FieldVerification(field_name, sval, NEEDS_REVIEW,
            "Scanned document and the AI flagged low confidence here.", page, snippet)
    if is_number:
        if _arithmetic_ok(field_name, data):
            return FieldVerification(field_name, sval, VERIFIED,
                "No embedded text, but the figures reconcile arithmetically.", page, snippet)
        return FieldVerification(field_name, sval, NEEDS_REVIEW,
            "Scanned document — number could not be independently confirmed.", page, snippet)
    if field_name in _HIGH_RISK_TEXT:
        return FieldVerification(field_name, sval, NEEDS_REVIEW,
            "Scanned document — no embedded text to confirm this identifier.", page, snippet)
    return FieldVerification(field_name, sval, NEEDS_REVIEW,
        "Scanned document — not independently verified.", page, snippet)


def verify_extraction(data: InvoiceData, file_bytes: bytes, mime: str) -> VerificationReport:
    pages = extract_pdf_text(file_bytes, mime)
    has_text = pages is not None
    method = ("embedded PDF text (PyMuPDF)" if has_text
              else "no independent text (scan/image) — arithmetic + AI honesty only")
    ev_map = {e.field: e for e in data.field_evidence}
    fields = [_verify_one(f, getattr(data, f), pages, has_text, ev_map.get(f), data)
              for f in IMPORTANT_FIELDS]
    return VerificationReport(method, has_text, fields)
