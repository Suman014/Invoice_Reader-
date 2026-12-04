# The Invoice That Almost Got Paid — InvoiceIQ

> _Your name here_ · SmartDocs Associate Developer challenge

A trust-first invoice extraction tool for a city council's accounts team. A clerk uploads
a supplier invoice; AI reads it; an **independent check** verifies that reading; deterministic
rules validate the maths and catch duplicates; and the clerk makes the final call. **Nothing
is ever auto-paid, and no extracted value is ever changed silently.**

- **Live demo:** _add your Streamlit Community Cloud link_
- **Demo video (3–5 min):** _add your unlisted link_

---

## The problem, in my words

The council retypes hundreds of supplier invoices a week by hand, and mistakes slip through —
one invoice was even paid twice. They want a tool that reads an invoice into structured data a
clerk can **trust**. The hard part isn't extraction (any model can read a PDF); it's telling the
clerk **what is safe to approve and what needs a human look** — because an AI that confidently
misreads `30691` as `80691`, or `₹3,500` as `₹8,500`, is exactly how money goes out the door wrong.
So the product is really a *trust* tool, not an *extraction* tool.

## Questions I asked (and the answers), and questions I'd still ask

Full list in [QUESTIONS_AND_ASSUMPTIONS.md](QUESTIONS_AND_ASSUMPTIONS.md). The ones that most
shaped the build:

- **Can invoice data (with supplier bank details / personal data) be sent to a hosted, US-based AI
  API, or must processing stay in the UK/on-prem?** This is potentially a blocker for the whole
  approach. I isolated the AI call behind one module so the model can be swapped for a compliant
  one without touching the rest.
- **What caused the double payment — same supplier sending twice, or two clerks keying it twice?**
  It determines where duplicate detection must live. I built content-based detection that persists
  across sessions.
- **Is there a hard monetary threshold above which a human must always review, regardless of
  confidence?** I assumed "a human always makes the final call" as the safe default.

## Assumptions I made

- A human always makes the final payment decision; the tool only extracts, verifies and flags.
- GBP is typical but any currency is read and shown.
- Duplicate detection is scoped to invoices this tool has seen (SQLite); a real deployment would
  query the live payment system's history.
- Sending invoices to a hosted AI API is acceptable **for this prototype** (flagged as the key
  question for the council).
- "Safe to approve" = all maths reconciles, no missing critical field, no duplicate, nothing the
  independent check contradicts, not future-dated. Anything else → human review.

## What I built and how to run it

**Pipeline:** Upload → *(optional)* Preview → Process → AI extraction → independent verification →
financial validation → duplicate detection → human review → approve + audit.

**Key trust features**
- **Independent verification** (`verification.py`): for digital PDFs, PyMuPDF extracts the document's
  own embedded text and cross-checks every field the AI read. Where they disagree, a character-confusion
  model (3↔8, 6↔9, 0↔O, 1↔I, 5↔S, 2↔Z, decimal shifts) surfaces the document's value as a suggestion —
  it is **never applied automatically**. Each field gets a status: **VERIFIED / NEEDS REVIEW / FAILED / N/A**.
- **Financial validation** (`validators.py`): line items → subtotal, qty×unit price → line amount,
  subtotal + tax → total, decimal-precision, currency presence, date sanity, with configurable tolerances.
- **Duplicate detection**: normalised exact match (`vendor | invoice# | total`, punctuation/case-insensitive,
  filename/format-independent) plus a **cautious one-character fuzzy** match — flagged for review, never auto-rejected.
- **Human-in-the-loop**: editable fields, document preview beside the data, a confirmation gate for
  unresolved fields, and a full audit trail (AI original → corrected value, reason, verification method, timestamp).

### Architecture
```
app.py            Streamlit UI: sidebar nav, light/dark toggle, Dashboard / Upload & Process /
                  History / Verification Logs, document preview, split-screen analysis
extractor.py      Gemini call (structured JSON, retry + model fallback + timeout). Only AI module.
verification.py   Independent PyMuPDF-text check + character-confusion engine (no AI)
validators.py     Deterministic financial / date / duplicate rules (no AI)
schema.py         Pydantic models (the exact JSON shape Gemini must return)
preview.py        PDF page rendering + image zoom/rotate (reads original only)
db.py             SQLite: invoices, statuses, corrections, cross-session duplicate detection
theme.py          Light (enterprise) + dark palettes, swappable at runtime
tools/            make_samples.py (test invoices), run_verification.py (scoring harness)
```

### Tech stack
Streamlit · Python · Google Gemini (free tier, `gemini-flash-lite-latest` with fallback) ·
PyMuPDF · Pillow · Pydantic · Pandas · SQLite.

### Run locally
```bash
python3 -m venv .venv
./.venv/bin/pip install -r requirements.txt
# provide your key (either works):
mkdir -p .streamlit && echo 'GEMINI_API_KEY = "YOUR_KEY"' > .streamlit/secrets.toml
#   or: export GEMINI_API_KEY="YOUR_KEY"
./.venv/bin/streamlit run app.py          # opens http://localhost:8501
```
Get a free key at https://aistudio.google.com/apikey.

### Deploy (Streamlit Community Cloud)
Push to GitHub → create an app pointing at `app.py` → add `GEMINI_API_KEY` in the app's **Secrets**.
No system packages needed (we deliberately avoided Tesseract/LibreOffice so it deploys cleanly).

## How I checked it works

[VERIFICATION_LOG.md](VERIFICATION_LOG.md) is generated by `tools/run_verification.py`, which runs
**10 controlled test invoices** (with known ground truth and specific defects) through the *real*
pipeline — live Gemini extraction, independent verification, validation, duplicate detection — and
scores each result. Latest run: **10/10 handled correctly, 0 false approvals, 0 false flags.**
Cases include: clean GBP and EUR invoices, broken total, line-item maths error, missing invoice
number, bad dates, an exact duplicate, a one-character near-duplicate, a 15-line invoice, and a
rasterised scan with no text layer. The log also measures false approvals vs false flags — not just
extraction accuracy — because for a payments tool a missed error is far worse than an over-cautious flag.

## How I used AI tools

- **Google Gemini** is the extraction engine (structured JSON output, retry + model fallback).
- I used an AI coding assistant (Claude Code) to scaffold and iterate on the modules. I reviewed and
  tested every line — e.g. I caught and fixed a 5-minute hang (missing request timeout + retry stacking
  on an overloaded model), a deprecated model id, and tuned the model choice from measured latency.
- The independent verification deliberately does **not** trust the model's self-reported confidence;
  it checks against the document's own text and arithmetic.

## What I'd do next with more time

- Real independent OCR (Tesseract) for scans, with careful false-flag tuning, behind a worker so it
  doesn't bloat the web deploy.
- DOC/DOCX ingestion; a proper object store for original files; a real database and auth.
- Integrate with the payment system for true cross-system duplicate detection.
- Source-location highlighting on the document when a field is selected.

## Demo: _add link to a 3–5 minute video_
