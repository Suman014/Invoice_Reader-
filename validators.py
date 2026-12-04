"""Deterministic trust checks that run AFTER extraction.

The AI reads the invoice; this module decides whether a clerk can trust the reading.
None of this uses AI — these are plain, auditable rules. That separation is deliberate:
a clerk (or an auditor) can understand exactly why something was flagged.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import List, Optional

from schema import InvoiceData

# Default money tolerances. Absolute covers penny rounding; relative scales with size.
# Both are overridable per call so different councils / invoice sizes can tune them.
MONEY_TOL = 0.02          # absolute, in currency units
REL_TOL = 0.0             # fraction of the larger amount (0 = off by default)


def _tol(amount: float, abs_tol: float, rel_tol: float) -> float:
    return max(abs_tol, abs(amount) * rel_tol)


def _decimals(value: float) -> int:
    s = f"{value!r}"
    return len(s.split(".")[1]) if "." in s else 0

# Fields a clerk cannot pay without. Missing any of these => must review.
CRITICAL_FIELDS = {
    "vendor_name": "vendor",
    "invoice_number": "invoice number",
    "total": "total amount",
    "invoice_date": "invoice date",
}

# Date formats we try, UK-first (council context -> day/month/year).
_DATE_FORMATS = [
    "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d/%m/%y",
    "%Y-%m-%d", "%Y/%m/%d",
    "%d %b %Y", "%d %B %Y", "%b %d, %Y", "%B %d, %Y",
    "%d %b %y", "%d %B %y",
]


@dataclass
class Flag:
    level: str      # "error" (blocks approval) or "warning" (caution)
    message: str


@dataclass
class TrustReport:
    verdict: str                    # "approve" or "review"
    flags: List[Flag] = field(default_factory=list)
    line_items_sum: Optional[float] = None

    @property
    def is_safe(self) -> bool:
        return self.verdict == "approve"


def _try_parse_date(value: Optional[str]) -> Optional[date]:
    if not value:
        return None
    v = value.strip()
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(v, fmt).date()
        except ValueError:
            continue
    return None  # unparseable -> we simply don't run date checks on it


def _sum_line_items(data: InvoiceData) -> Optional[float]:
    amounts = [li.amount for li in data.line_items if li.amount is not None]
    if not amounts:
        return None
    return round(sum(amounts), 2)


def _norm_vendor(s: Optional[str]) -> str:
    # Lowercase, drop punctuation, collapse whitespace: "ACME Ltd." == "acme  ltd".
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (s or "").lower())).strip()


def _norm_invnum(s: Optional[str]) -> str:
    # Keep only alphanumerics so "INV-2024 0412" == "inv20240412".
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def _levenshtein(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a or not b:
        return len(a) + len(b)
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def invoice_fingerprint(data: InvoiceData) -> Optional[str]:
    """A stable, NORMALISED key for duplicate detection.

    Normalisation means the same invoice re-uploaded with different spacing, punctuation
    or filename still produces the same fingerprint (duplicate detection is content-based,
    so a different filename or file format never hides a duplicate).
    """
    vendor = _norm_vendor(data.vendor_name)
    inv = _norm_invnum(data.invoice_number)
    total = data.total
    if inv and total is not None:
        return f"{vendor}|{inv}|{round(total, 2)}"
    # No invoice number: fall back to vendor + date + total (weaker, but better than nothing).
    if vendor and total is not None and data.invoice_date:
        return f"{vendor}|{_norm_invnum(data.invoice_date)}|{round(total, 2)}"
    return None  # not enough identity to judge duplication


def _near_duplicate(data: InvoiceData, seen: dict) -> Optional[str]:
    """Cautious fuzzy match: same vendor + same total, invoice number differing by ONE
    character (e.g. a single confused digit). Returns the matching label, or None.
    Deliberately conservative to avoid false 'duplicate' accusations."""
    if data.total is None:
        return None
    vendor, inv, total = _norm_vendor(data.vendor_name), _norm_invnum(data.invoice_number), round(data.total, 2)
    if not inv:
        return None
    for fp, label in seen.items():
        parts = fp.split("|")
        if len(parts) != 3:
            continue
        s_vendor, s_inv, s_total = parts
        if s_vendor == vendor and s_total == str(total) and s_inv != inv and _levenshtein(s_inv, inv) == 1:
            return label
    return None


def check_invoice(
    data: InvoiceData,
    seen_fingerprints: Optional[dict] = None,
    today: Optional[date] = None,
    abs_tol: float = MONEY_TOL,
    rel_tol: float = REL_TOL,
) -> TrustReport:
    """Run every trust rule and return a verdict + human-readable flags.

    `seen_fingerprints` maps fingerprint -> label of a previously processed invoice.
    `abs_tol` / `rel_tol` make the money tolerances configurable (absolute + relative).
    """
    today = today or date.today()
    flags: List[Flag] = []

    # 1) Missing critical fields ------------------------------------------------
    for field_name, label in CRITICAL_FIELDS.items():
        if getattr(data, field_name) in (None, "", []):
            flags.append(Flag("error", f"Missing {label} — cannot be read from the invoice."))

    # 2) Math: line items -> subtotal ------------------------------------------
    items_sum = _sum_line_items(data)
    if items_sum is not None and data.subtotal is not None:
        if abs(items_sum - data.subtotal) > _tol(data.subtotal, abs_tol, rel_tol):
            flags.append(Flag(
                "error",
                f"Line items add up to {items_sum:.2f} but the subtotal says "
                f"{data.subtotal:.2f} — they don't reconcile.",
            ))

    # 2b) Math: per line item, quantity x unit price -> amount -----------------
    for idx, li in enumerate(data.line_items, 1):
        if li.quantity is not None and li.unit_price is not None and li.amount is not None:
            expected = round(li.quantity * li.unit_price, 2)
            if abs(expected - li.amount) > _tol(li.amount, abs_tol, rel_tol):
                desc = (li.description or f"line {idx}")[:40]
                flags.append(Flag(
                    "error",
                    f"'{desc}': {li.quantity:g} × {li.unit_price:.2f} = {expected:.2f}, "
                    f"but the line amount says {li.amount:.2f}.",
                ))

    # 3) Math: subtotal + tax -> total -----------------------------------------
    if data.total is not None:
        base = data.subtotal if data.subtotal is not None else items_sum
        if base is not None:
            expected = round(base + (data.tax or 0.0), 2)
            if abs(expected - data.total) > _tol(data.total, abs_tol, rel_tol):
                tax_txt = f" + tax {data.tax:.2f}" if data.tax else ""
                flags.append(Flag(
                    "error",
                    f"{base:.2f}{tax_txt} should total {expected:.2f}, but the invoice "
                    f"total says {data.total:.2f} — they don't reconcile.",
                ))

    # 3b) Decimal precision: money should have at most 2 decimal places ---------
    for fname in ("subtotal", "tax", "total"):
        val = getattr(data, fname)
        if val is not None and _decimals(val) > 2:
            flags.append(Flag("warning",
                f"{fname.capitalize()} {val} has more than 2 decimal places — possible "
                f"misread decimal point."))

    # 3c) Currency present ------------------------------------------------------
    if data.total is not None and not (data.currency or "").strip():
        flags.append(Flag("warning", "No currency was identified — confirm before paying."))

    # 4) Date sanity ------------------------------------------------------------
    inv_d = _try_parse_date(data.invoice_date)
    due_d = _try_parse_date(data.due_date)
    if inv_d and inv_d > today:
        flags.append(Flag("warning", f"Invoice is dated in the future ({data.invoice_date})."))
    if inv_d and due_d and due_d < inv_d:
        flags.append(Flag("warning", "Due date is before the invoice date."))

    # 5) Negative / zero totals -------------------------------------------------
    if data.total is not None and data.total <= 0:
        flags.append(Flag("warning", f"Total is {data.total:.2f} — zero or negative."))

    # 6) Duplicate detection ----------------------------------------------------
    fp = invoice_fingerprint(data)
    if seen_fingerprints and fp and fp in seen_fingerprints:
        flags.append(Flag(
            "error",
            f"DUPLICATE — matches an invoice already approved this session "
            f"({seen_fingerprints[fp]}). This is exactly how an invoice gets paid twice.",
        ))
    elif seen_fingerprints:
        # Cautious fuzzy: near-identical invoice number (one character off). Flag only —
        # never auto-reject, because it could be two genuinely different invoices.
        near = _near_duplicate(data, seen_fingerprints)
        if near:
            flags.append(Flag(
                "warning",
                f"POSSIBLE duplicate — same vendor and total as '{near}', with an invoice "
                f"number differing by one character. Could be a misread digit; confirm by eye.",
            ))

    # 7) Model's own low-confidence flags --------------------------------------
    for fname in data.low_confidence_fields:
        flags.append(Flag("warning", f"The AI was unsure about '{fname}' — verify it by eye."))
    if data.notes:
        flags.append(Flag("warning", f"Note from the reader: {data.notes}"))

    verdict = "review" if flags else "approve"
    return TrustReport(verdict=verdict, flags=flags, line_items_sum=items_sum)
