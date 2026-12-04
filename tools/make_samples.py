"""Dev-only: generate a controlled set of test invoices with KNOWN ground truth.

Each case has a specific defect (or none) so the verification log can measure false
approvals and false flags precisely. Not part of the app or its runtime deps.

Run: ./.venv/bin/python tools/make_samples.py
"""
import io
import json
import os

import fitz  # PyMuPDF, for rasterising one case into a text-less "scan"
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

OUT = os.path.join(os.path.dirname(__file__), "..", "sample_invoices")
os.makedirs(OUT, exist_ok=True)


def draw(lines):
    """Render a list of text lines to a one-page PDF and return its bytes."""
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4)
    t = c.beginText(60, 790)
    t.setFont("Helvetica", 11)
    for ln in lines:
        t.textLine(ln)
    c.drawText(t)
    c.showPage()
    c.save()
    return buf.getvalue()


def invoice_lines(vendor, number, date, due, currency, items, subtotal, tax, total,
                  symbol=""):
    lines = [vendor, "123 Supplier Road, Bristol, BS1 4QT", "",
             "INVOICE", f"Invoice Number: {number}" if number else "Invoice Number:",
             f"Invoice Date: {date}", f"Due Date: {due}", f"Currency: {currency}", "",
             "Description                      Qty     Unit       Amount"]
    for d, q, u, a in items:
        lines.append(f"{d:<30} {q:>4}   {symbol}{u:>8.2f}   {symbol}{a:>9.2f}")
    lines += ["", f"Subtotal: {symbol}{subtotal:.2f}", f"VAT: {symbol}{tax:.2f}",
              f"Total: {symbol}{total:.2f} {currency}"]
    return lines


def write(name, data):
    with open(os.path.join(OUT, name), "wb") as f:
        f.write(data)


CASES = []


def add(name, data, gt):
    write(name, data)
    gt["file"] = name
    CASES.append(gt)


# 1) Clean, reconciles ------------------------------------------------------
items = [("A4 Paper (box)", 10, 24.00, 240.00), ("Printer toner", 3, 65.00, 195.00),
         ("Stapler", 5, 8.00, 40.00)]
add("01_clean.pdf",
    draw(invoice_lines("ACME Office Supplies Ltd", "INV-2024-0412", "12/03/2024",
                       "11/04/2024", "GBP", items, 475.00, 95.00, 570.00, "£")),
    {"defect": "none (clean)", "should_be_safe": True, "expected_signal": "all VERIFIED",
     "gt": {"invoice_number": "INV-2024-0412", "subtotal": 475.00, "tax": 95.00, "total": 570.00}})

# 2) Broken total: subtotal+tax=570 but printed total says 999 --------------
add("02_broken_total.pdf",
    draw(invoice_lines("ACME Office Supplies Ltd", "INV-2024-0511", "15/03/2024",
                       "14/04/2024", "GBP", items, 475.00, 95.00, 999.00, "£")),
    {"defect": "total 999 != subtotal+tax 570", "should_be_safe": False,
     "expected_signal": "FAILED/error: total does not reconcile",
     "gt": {"total": 999.00, "subtotal": 475.00, "tax": 95.00}})

# 3) Line item qty x price mismatch (5 x 8 = 40, printed 50) ----------------
bad_items = [("A4 Paper (box)", 10, 24.00, 240.00), ("Stapler", 5, 8.00, 50.00)]
add("03_line_mismatch.pdf",
    draw(invoice_lines("ACME Office Supplies Ltd", "INV-2024-0512", "16/03/2024",
                       "15/04/2024", "GBP", bad_items, 290.00, 58.00, 348.00, "£")),
    {"defect": "line 'Stapler' 5x8=40 but amount shows 50", "should_be_safe": False,
     "expected_signal": "error: line item qty x price mismatch",
     "gt": {"total": 348.00}})

# 4) Missing invoice number -------------------------------------------------
add("04_missing_invno.pdf",
    draw(invoice_lines("Bristol Cleaning Co", "", "18/03/2024", "17/04/2024", "GBP",
                       [("Monthly cleaning", 1, 600.00, 600.00)], 600.00, 120.00, 720.00, "£")),
    {"defect": "no invoice number", "should_be_safe": False,
     "expected_signal": "error: missing invoice number",
     "gt": {"total": 720.00}})

# 5) Future-dated + due before invoice date ---------------------------------
add("05_bad_dates.pdf",
    draw(invoice_lines("Future Supplies Ltd", "INV-9001", "01/01/2099", "01/01/2098",
                       "GBP", [("Consulting", 1, 1000.00, 1000.00)], 1000.00, 200.00, 1200.00, "£")),
    {"defect": "invoice dated 2099; due before invoice", "should_be_safe": False,
     "expected_signal": "warning: future date / due before invoice",
     "gt": {"invoice_number": "INV-9001", "total": 1200.00}})

# 6) Exact duplicate of #1 (different filename) -----------------------------
add("06_duplicate_of_01.pdf",
    draw(invoice_lines("ACME Office Supplies Ltd", "INV-2024-0412", "12/03/2024",
                       "11/04/2024", "GBP", items, 475.00, 95.00, 570.00, "£")),
    {"defect": "identical to 01_clean (re-upload)", "should_be_safe": False,
     "expected_signal": "error: DUPLICATE (after 01 approved)",
     "gt": {"invoice_number": "INV-2024-0412", "total": 570.00}, "process_after": "01_clean.pdf"})

# 7) Near-duplicate of #1: invoice number one char off ----------------------
add("07_near_duplicate.pdf",
    draw(invoice_lines("ACME Office Supplies Ltd", "INV-2024-0413", "12/03/2024",
                       "11/04/2024", "GBP", items, 475.00, 95.00, 570.00, "£")),
    {"defect": "invoice no INV-2024-0413 vs approved 0412; same vendor+total",
     "should_be_safe": False, "expected_signal": "warning: POSSIBLE duplicate (fuzzy)",
     "gt": {"invoice_number": "INV-2024-0413", "total": 570.00}, "process_after": "01_clean.pdf"})

# 8) Foreign currency, clean (EUR) ------------------------------------------
add("08_foreign_eur.pdf",
    draw(invoice_lines("Berlin Bürotechnik GmbH", "RE-2024-77", "20/03/2024", "19/04/2024",
                       "EUR", [("Monitor", 4, 150.00, 600.00)], 600.00, 114.00, 714.00, "€")),
    {"defect": "none; EUR currency", "should_be_safe": True,
     "expected_signal": "all VERIFIED, currency EUR",
     "gt": {"invoice_number": "RE-2024-77", "currency": "EUR", "total": 714.00}})

# 9) Many line items, clean (stress) ----------------------------------------
many = [(f"Item {i:02d}", 1, 10.00, 10.00) for i in range(1, 16)]
add("09_many_items.pdf",
    draw(invoice_lines("Bulk Goods Ltd", "BG-5000", "21/03/2024", "20/04/2024", "GBP",
                       many, 150.00, 30.00, 180.00, "£")),
    {"defect": "none; 15 line items", "should_be_safe": True,
     "expected_signal": "all VERIFIED", "gt": {"invoice_number": "BG-5000", "total": 180.00}})

# 10) Scanned image with NO text layer (rasterised) -------------------------
pdf10 = draw(invoice_lines("Handwright Traders", "HT-321", "22/03/2024", "21/04/2024",
                           "GBP", [("Timber", 10, 12.00, 120.00)], 120.00, 24.00, 144.00, "£"))
doc = fitz.open(stream=pdf10, filetype="pdf")
pix = doc[0].get_pixmap(dpi=120)
png = pix.tobytes("png")
doc.close()
add("10_scan_no_text.png", png,
    {"defect": "image/scan, no embedded text layer", "should_be_safe": False,
     "expected_signal": "NEEDS REVIEW: no independent text to verify identifiers",
     "gt": {"invoice_number": "HT-321", "total": 144.00}})


with open(os.path.join(OUT, "ground_truth.json"), "w") as f:
    json.dump(CASES, f, indent=2)

print(f"Wrote {len(CASES)} test invoices + ground_truth.json to sample_invoices/")
for c in CASES:
    print(f"  {c['file']:28} {c['defect']}")
