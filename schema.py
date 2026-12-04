"""Data model for an extracted invoice.

This schema is handed directly to Gemini as the required JSON output shape, so the
model returns data in exactly this structure. Every field is Optional because a real
invoice (especially a messy scan) may be missing anything — a missing field is a fact
we want to surface to the clerk, not a crash.
"""
from __future__ import annotations

from typing import List, Optional

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    description: Optional[str] = Field(None, description="What the line is charging for")
    quantity: Optional[float] = Field(None, description="Quantity, if shown")
    unit_price: Optional[float] = Field(None, description="Price per unit, if shown")
    amount: Optional[float] = Field(None, description="Line total for this row")


class FieldEvidence(BaseModel):
    """Where the model says it read a value from. This is a CLAIM by the model, not
    proof — verification.py cross-checks it against the document's own embedded text."""
    field: str = Field(description="Which field this evidence is for, e.g. 'total' or 'invoice_number'")
    page: Optional[int] = Field(None, description="1-based page number the value was read from")
    snippet: Optional[str] = Field(
        None, description="Short VERBATIM text from the document around the value (do not paraphrase)"
    )
    confidence: Optional[str] = Field(
        None, description="Your honest self-confidence for this field: 'high', 'medium' or 'low'"
    )


class InvoiceData(BaseModel):
    # --- Who / what ---
    vendor_name: Optional[str] = Field(None, description="Supplier / company that issued the invoice")
    vendor_address: Optional[str] = Field(None, description="Supplier address if present")
    invoice_number: Optional[str] = Field(None, description="The invoice's own reference number")
    po_number: Optional[str] = Field(None, description="Purchase order number if present")

    # --- Dates (keep them exactly as written on the invoice) ---
    invoice_date: Optional[str] = Field(None, description="Issue date, as printed on the invoice")
    due_date: Optional[str] = Field(None, description="Payment due date, as printed")

    # --- Money ---
    currency: Optional[str] = Field(None, description="Currency code or symbol, e.g. GBP or £")
    line_items: List[LineItem] = Field(default_factory=list, description="Itemised charges")
    subtotal: Optional[float] = Field(None, description="Total before tax")
    tax: Optional[float] = Field(None, description="Tax / VAT amount")
    total: Optional[float] = Field(None, description="Grand total actually payable")

    # --- The model's own honesty signal ---
    low_confidence_fields: List[str] = Field(
        default_factory=list,
        description=(
            "Names of fields above that you were NOT confident about — e.g. blurry, "
            "ambiguous, or guessed. Be honest; this drives whether a human must check."
        ),
    )
    notes: Optional[str] = Field(
        None, description="Anything unusual a clerk should know (poor scan, cut-off text, etc.)"
    )
    field_evidence: List[FieldEvidence] = Field(
        default_factory=list,
        description=(
            "For each important field you extracted (vendor_name, invoice_number, "
            "invoice_date, due_date, currency, subtotal, tax, total), add one entry with "
            "the page and a short VERBATIM snippet of the text you read it from, plus your "
            "honest confidence. Omit fields that are not present. Never invent a snippet."
        ),
    )
