# Questions & Assumptions

The brief asks me to decide what I'd need to know from the council, write down those
questions, and — where I can't get answers — state the assumption I made and carry on.
This is that note.

---

## Questions I would ask the council

### About the risk they actually care about
1. **The double-payment incident** — how did it happen? Same invoice submitted twice by
   the same supplier, or the same invoice entered twice by two clerks? The answer changes
   where duplicate detection should live (per-upload vs. across the whole system).
2. What makes an invoice "safe to approve" *in their words*? Is there a monetary threshold
   above which a human must always look, regardless of how confident the tool is?
3. Who is accountable if the tool extracts a wrong number and it gets paid? That tells me
   how conservative the "safe to approve" bar should be.

### About the invoices themselves
4. What's the real mix of formats? Native PDFs vs. scans vs. photos? Roughly what % are
   poor-quality scans or handwritten?
5. One currency (GBP) or several? Any foreign suppliers?
6. Are there standard council PO numbers / cost codes that should be extracted and matched?
7. What's the tax situation — single VAT rate, mixed rates, reverse-charge, exempt lines?
8. Typical number of line items? (A utilities bill vs. a 200-line equipment order are very
   different extraction problems.)

### About the workflow
9. Where does the extracted data go next — exported as CSV, pushed into the payment system
   via API, or copied by hand? That decides the output format.
10. Does a clerk correct fields in the tool, or just approve/reject and send the whole thing
    back? (I assumed approve/flag + manual correction.)
11. Is there an existing supplier master list we could validate the vendor name against?
12. How long must processed invoices and their audit trail be retained?

### About constraints (they said "real customer, real constraints")
13. **Data residency / privacy** — invoices contain supplier bank details and personal data.
    Is sending them to a third-party AI API (US-hosted) acceptable, or must processing stay
    in the UK / on-prem? This is potentially a blocker for the whole AI approach and is the
    single most important question.
14. Expected volume ("hundreds a week") — peak per day? Decides whether batch upload matters.
15. Accessibility requirements (public sector — likely WCAG / GDS standards)?

---

## Assumptions I made (because I had no answers)

| # | Assumption | Why | Risk if wrong |
|---|-----------|-----|---------------|
| 1 | **A human always makes the final payment decision.** The tool extracts and *flags*; it never auto-approves a payment. | The whole brief is about trust; auto-paying is the exact failure they described. | Low — this is the safe default. |
| 2 | Single clerk, one invoice at a time (no batch/concurrent users). | Simplest workflow that satisfies the brief; "hundreds a week" is still one-at-a-time for a clerk. | Medium — real deployment needs batch + a shared store. Noted as a known limit. |
| 3 | Currency is GBP but the tool reads whatever currency appears and shows it. | UK city council. | Low. |
| 4 | Duplicate detection is scoped to invoices seen *in this session/store*, keyed on (vendor + invoice no. + total). | No access to their payment system's history. | Medium — real dedup must query the live payment system. Clearly flagged. |
| 5 | Sending invoices to a hosted AI API is acceptable for this prototype. | Can't build AI extraction otherwise; flagged Q13 as the real blocker. | **High** — may be unacceptable for real PII. Called out prominently in the README. |
| 6 | "Safe to approve" = all math reconciles, no missing core fields, no duplicate, no low-confidence field, not future-dated. Anything else → "needs review." | Conservative, errs toward human review. | Low — tunable thresholds. |
| 7 | No persistence beyond the demo session (in-memory / small file store). | Prototype, no DB provisioned. | Medium — known limit. |
| 8 | Output is on-screen + CSV export; no direct payment-system integration. | No API to integrate against. | Low. |

---

## The one that matters most

**Assumption #5 (sending PII to a hosted AI API).** For a real council this could be a hard
legal blocker. If the answer to Q13 is "data must stay in the UK," the right architecture is
a self-hosted / UK-region model, which changes the deployment entirely. I built the prototype
on a hosted API to prove the UX and the trust logic, but the extraction is isolated behind a
single module so the model can be swapped for a compliant one without touching the rest.
