"""InvoiceIQ — AI invoice extraction & verification for a council accounts team.

Flow: Upload → (optional) Preview → Process → AI extraction → independent verification
→ validation → duplicate check → human review → approve + audit. Nothing is auto-paid;
no value is ever changed silently. Preview and Process are independent user actions.
"""
from __future__ import annotations

import html
import json
import os
import uuid

import pandas as pd
import streamlit as st

import db
import preview
import theme
from extractor import SUPPORTED_MIME, ExtractionError, extract_invoice
from schema import InvoiceData, LineItem
from validators import check_invoice, invoice_fingerprint
from verification import (FAILED, NEEDS_REVIEW, NOT_AVAILABLE, VERIFIED,
                          verify_extraction)

st.set_page_config(page_title="InvoiceIQ", page_icon="🧾", layout="wide")

FIELD_KEYS = ["vendor_name", "vendor_address", "invoice_number", "po_number",
              "invoice_date", "due_date", "currency", "subtotal", "tax", "total"]
STATUS_CHIP = {VERIFIED: ("ok", "✓ VERIFIED"), NEEDS_REVIEW: ("warn", "⚠ NEEDS REVIEW"),
               FAILED: ("bad", "✗ FAILED"), NOT_AVAILABLE: ("na", "– N/A")}
BADGE = {"VERIFIED": ("ok", "Verified"), "NEEDS REVIEW": ("warn", "Needs Review"),
         "POTENTIAL DUPLICATE": ("bad", "Potential Duplicate")}


# --- session defaults ------------------------------------------------------
st.session_state.setdefault("theme", "light")
st.session_state.setdefault("page", "Dashboard")
st.session_state.setdefault("upload", None)
st.session_state.setdefault("upload_sig", None)
st.session_state.setdefault("current", None)
st.session_state.setdefault("show_preview", False)

st.markdown(theme.build_css(st.session_state.theme), unsafe_allow_html=True)


def get_api_key():
    try:
        if st.secrets.get("GEMINI_API_KEY"):
            return st.secrets["GEMINI_API_KEY"]
    except Exception:
        pass
    return os.environ.get("GEMINI_API_KEY")


def to_float(x):
    try:
        return float(str(x).replace(",", "").replace("£", "").replace("$", "").replace("€", "").replace("₹", "").strip())
    except (ValueError, AttributeError):
        return None


def chip(cls, text):
    return f'<span class="chip {cls}">{text}</span>'


# --- sidebar ---------------------------------------------------------------
with st.sidebar:
    st.markdown('<div class="brand">Invoice<span class="dot">IQ</span></div>', unsafe_allow_html=True)
    st.caption("Accounts Payable · City Council")
    st.markdown("---")
    pages = ["Dashboard", "Upload & Process", "Invoice History", "Verification Logs"]
    st.session_state.page = st.radio("Navigation", pages,
                                     index=pages.index(st.session_state.page)
                                     if st.session_state.page in pages else 0,
                                     label_visibility="collapsed")
    st.markdown("---")
    dark = st.toggle("Dark mode", value=(st.session_state.theme == "dark"))
    new_theme = "dark" if dark else "light"
    if new_theme != st.session_state.theme:
        st.session_state.theme = new_theme
        st.rerun()
    st.markdown("---")
    st.caption("👤 Accounts Department")
    st.caption("❓ Help & Support")

page = st.session_state.page
api_key = get_api_key()


def top(title, crumb):
    st.markdown(f'<div class="crumb">{crumb}</div><div class="page-title">{title}</div>',
                unsafe_allow_html=True)
    st.write("")


# ===========================================================================
# DASHBOARD
# ===========================================================================
def page_dashboard():
    top("Good afternoon, Accounts Team", "Home / Dashboard")
    s = db.stats()
    cols = st.columns(4)
    cards = [("Total Invoices", s["total"], "🗂️"), ("Verified", s["verified"], "✅"),
             ("Needs Review", s["needs_review"], "⚠️"), ("Potential Duplicates", s["duplicates"], "🚩")]
    for col, (lbl, num, icon) in zip(cols, cards):
        col.markdown(f'<div class="stat"><div class="lbl">{icon} {lbl}</div>'
                     f'<div class="num">{num}</div></div>', unsafe_allow_html=True)
    st.write("")
    rows = db.all_invoices()
    st.markdown('<div class="section-label">Recent invoices</div>', unsafe_allow_html=True)
    if not rows:
        st.markdown('<div class="card">No invoices processed yet. Head to '
                    '<b>Upload &amp; Process</b> to add one.</div>', unsafe_allow_html=True)
        if st.button("+ Upload Invoice", type="primary"):
            st.session_state.page = "Upload & Process"
            st.rerun()
        return
    df = pd.DataFrame([{
        "Invoice #": r["invoice_number"], "Vendor": r["vendor_name"],
        "Date": r["invoice_date"], "Amount": r["total"],
        "Processed": r["created_at"][:16].replace("T", " "), "Status": r["status"],
    } for r in rows[:10]])
    st.dataframe(df, use_container_width=True, hide_index=True)


# ===========================================================================
# UPLOAD & PROCESS
# ===========================================================================
def render_preview(up, key):
    b, mime = up["bytes"], up["mime"]
    if preview.is_pdf(mime):
        n = preview.pdf_page_count(b)
        st.session_state.setdefault(f"{key}_pg", 0)
        st.session_state.setdefault(f"{key}_zoom", 1.4)
        c1, c2, c3, c4 = st.columns([1, 1, 2, 2])
        if c1.button("◀ Prev", key=f"{key}_prev") and st.session_state[f"{key}_pg"] > 0:
            st.session_state[f"{key}_pg"] -= 1
        if c2.button("Next ▶", key=f"{key}_next") and st.session_state[f"{key}_pg"] < n - 1:
            st.session_state[f"{key}_pg"] += 1
        c3.markdown(f"Page **{st.session_state[f'{key}_pg']+1}** of **{n}**")
        st.session_state[f"{key}_zoom"] = c4.slider("Zoom", 0.8, 3.0,
                                                     st.session_state[f"{key}_zoom"], 0.2, key=f"{key}_zs")
        png = preview.render_pdf_page(b, st.session_state[f"{key}_pg"], st.session_state[f"{key}_zoom"])
        if png:
            st.image(png, use_container_width=True)
        else:
            st.warning("Could not render this PDF for preview.")
    elif mime.startswith("image/"):
        st.session_state.setdefault(f"{key}_rot", 0)
        c1, c2 = st.columns([1, 3])
        if c1.button("⟳ Rotate 90°", key=f"{key}_rotbtn"):
            st.session_state[f"{key}_rot"] = (st.session_state[f"{key}_rot"] + 90) % 360
        width = c2.slider("Zoom (width px)", 300, 1200, 700, 50, key=f"{key}_iw")
        st.image(preview.rotate_image(b, st.session_state[f"{key}_rot"]), width=width)
    else:
        st.info("Preview is not available for this file type.")


def build_checklist(edited, report, vreport):
    errs = [f.message for f in report.flags if f.level == "error"]
    warns = [f.message for f in report.flags if f.level == "warning"]
    failed = [fv for fv in vreport.fields if fv.status == FAILED]
    dup = any("DUPLICATE" in m.upper() for m in errs + warns)
    math_bad = any("reconcile" in m or "=" in m for m in errs)
    date_bad = any("date" in m.lower() for m in warns)
    missing = any("Missing" in m for m in errs)
    out = []
    out.append(("bad" if missing else "ok", "Required fields present",
                "All mandatory fields read." if not missing else "; ".join(m for m in errs if "Missing" in m)))
    out.append(("ok" if edited.vendor_name else "warn", "Vendor details",
                edited.vendor_name or "No vendor name."))
    inv = vreport.by_name("invoice_number")
    out.append((STATUS_CHIP[inv.status][0] if inv else "na", "Invoice number", inv.reason if inv else "—"))
    out.append(("warn" if date_bad else "ok", "Invoice dates",
                "; ".join(m for m in warns if "date" in m.lower()) or "Dates consistent."))
    out.append(("bad" if math_bad else "ok", "Financial calculations",
                "; ".join(m for m in errs if "reconcile" in m or "=" in m) or "Figures reconcile."))
    out.append(("ok" if edited.tax is not None else "na", "Tax information",
                f"Tax {edited.tax}" if edited.tax is not None else "No tax line."))
    out.append(("bad" if dup else "ok", "Duplicate check",
                "; ".join(m for m in errs + warns if "DUPLICATE" in m.upper()) or "No duplicate found."))
    out.append(("bad" if failed else "ok", "Independent verification",
                f"{len(failed)} field(s) contradicted by the document." if failed
                else f"Checked via {vreport.method.split(' — ')[0]}."))
    return out


def page_upload():
    top("Upload & Process", "Home / Upload & Process")
    if not api_key:
        st.error("No Gemini API key found. Add `GEMINI_API_KEY` to `.streamlit/secrets.toml` "
                 "or the Streamlit Cloud Secrets.")
        return
    st.caption("Supported: PDF, PNG, JPG, JPEG, WEBP.  (DOC/DOCX are out of scope for this prototype.)")
    uploaded = st.file_uploader("Drag and drop your invoice here, or browse",
                                type=list(SUPPORTED_MIME))
    if uploaded is not None:
        sig = (uploaded.name, uploaded.size)
        if st.session_state.upload_sig != sig:
            ext = uploaded.name.rsplit(".", 1)[-1].lower()
            st.session_state.upload = {"name": uploaded.name, "bytes": uploaded.getvalue(),
                                       "mime": SUPPORTED_MIME.get(ext, ""), "size": uploaded.size}
            st.session_state.upload_sig = sig
            st.session_state.show_preview = False
            st.session_state.current = None

    up = st.session_state.upload
    if not up:
        return

    # File info card + independent Preview / Process actions
    st.markdown(
        f'<div class="card fileinfo">📄 <b>{html.escape(up["name"])}</b>'
        f'<span class="meta"> · {up["mime"] or "unknown"} · {up["size"]/1024:.1f} KB</span></div>',
        unsafe_allow_html=True)
    c1, c2, c3 = st.columns([1, 1, 4])
    if c1.button("👁 Preview"):
        st.session_state.show_preview = not st.session_state.show_preview
    process = c2.button("⚙ Process Invoice", type="primary")

    if st.session_state.show_preview:
        with st.container(border=True):
            cc1, cc2 = st.columns([6, 1])
            cc1.markdown("**Document preview**")
            if cc2.button("Close"):
                st.session_state.show_preview = False
                st.rerun()
            render_preview(up, "prev")

    if process:
        try:
            with st.status("Processing invoice…", expanded=True) as status:
                st.write("① Reading document…")
                st.write("② Extracting text & identifying fields…")
                data = extract_invoice(up["bytes"], up["name"], api_key)
                st.write("③ Verifying against the document…")
                st.write("④ Validating financial information…")
                st.write("⑤ Checking for duplicates…")
                st.write("⑥ Preparing verification results…")
                status.update(label="Processing complete", state="complete", expanded=False)
            st.session_state.current = {"token": uuid.uuid4().hex, "data": data,
                                        "filename": up["name"], "bytes": up["bytes"], "mime": up["mime"]}
        except ExtractionError as e:
            st.error(str(e))
            st.session_state.current = None

    if st.session_state.current:
        render_analysis()


def render_analysis():
    cur = st.session_state.current
    original: InvoiceData = cur["data"]
    token, filename = cur["token"], cur["filename"]
    low_conf = set(original.low_confidence_fields)

    pending = st.session_state.pop("_pending_apply", None)
    if pending:
        st.session_state[pending[0]] = pending[1]
    for k in FIELD_KEYS:
        sk = f"{token}:{k}"
        if sk not in st.session_state:
            v = getattr(original, k)
            st.session_state[sk] = "" if v is None else str(v)

    st.markdown("---")
    left, right = st.columns([1, 1])

    with left:
        st.markdown('<div class="section-label">Original document</div>', unsafe_allow_html=True)
        with st.expander("View original document", expanded=False):
            render_preview({"bytes": cur["bytes"], "mime": cur["mime"]}, "an")

    with right:
        st.markdown('<div class="section-label">Extracted information (editable)</div>', unsafe_allow_html=True)
        st.caption("Correct any value — verification and the verdict update live.")

        def lbl(name, text):
            return f"⚠️ {text}" if name in low_conf else text
        st.text_input(lbl("vendor_name", "Vendor"), key=f"{token}:vendor_name")
        a, b = st.columns(2)
        with a:
            st.text_input(lbl("invoice_number", "Invoice number"), key=f"{token}:invoice_number")
            st.text_input(lbl("invoice_date", "Invoice date"), key=f"{token}:invoice_date")
            st.text_input(lbl("currency", "Currency"), key=f"{token}:currency")
            st.text_input(lbl("subtotal", "Subtotal"), key=f"{token}:subtotal")
        with b:
            st.text_input(lbl("po_number", "PO number"), key=f"{token}:po_number")
            st.text_input(lbl("due_date", "Due date"), key=f"{token}:due_date")
            st.text_input(lbl("tax", "Tax / VAT"), key=f"{token}:tax")
            st.text_input(lbl("total", "Total"), key=f"{token}:total")
        st.text_input(lbl("vendor_address", "Vendor address"), key=f"{token}:vendor_address")

    st.markdown('<div class="section-label">Line items</div>', unsafe_allow_html=True)
    items_df = pd.DataFrame(
        [{"description": li.description, "quantity": li.quantity,
          "unit_price": li.unit_price, "amount": li.amount} for li in original.line_items]
        or [{"description": None, "quantity": None, "unit_price": None, "amount": None}])
    edited_items = st.data_editor(items_df, num_rows="dynamic", use_container_width=True, key=f"{token}:items")

    line_items = []
    for _, row in edited_items.iterrows():
        if any(pd.notna(row.get(k)) and str(row.get(k)).strip()
               for k in ("description", "quantity", "unit_price", "amount")):
            line_items.append(LineItem(
                description=str(row["description"]) if pd.notna(row["description"]) else None,
                quantity=to_float(row["quantity"]), unit_price=to_float(row["unit_price"]),
                amount=to_float(row["amount"])))

    def sv(k):
        return st.session_state.get(f"{token}:{k}", "").strip() or None

    edited = InvoiceData(
        vendor_name=sv("vendor_name"), vendor_address=sv("vendor_address"),
        invoice_number=sv("invoice_number"), po_number=sv("po_number"),
        invoice_date=sv("invoice_date"), due_date=sv("due_date"), currency=sv("currency"),
        line_items=line_items, subtotal=to_float(sv("subtotal")), tax=to_float(sv("tax")),
        total=to_float(sv("total")), low_confidence_fields=original.low_confidence_fields,
        notes=original.notes, field_evidence=original.field_evidence)

    seen = db.seen_fingerprints()
    seen.update(st.session_state.get("seen_session", {}))
    report = check_invoice(edited, seen_fingerprints=seen)
    vreport = verify_extraction(edited, cur["bytes"], cur["mime"])

    # Field verification — concise: surface only what needs attention
    st.markdown('<div class="section-label">Field verification</div>', unsafe_allow_html=True)
    st.caption(f"Checked via {vreport.method}")
    attention = [fv for fv in vreport.fields
                 if fv.status in (FAILED, NEEDS_REVIEW)
                 or (fv.status == NOT_AVAILABLE and fv.field in ("invoice_number", "total", "invoice_date"))]
    for fv in attention:
        cls, text = STATUS_CHIP[fv.status]
        cL, cR = st.columns([5, 2])
        ev = (f'<div class="ev">AI read it from p.{fv.evidence_page or "?"}: '
              f'“{html.escape((fv.evidence_snippet or "")[:80])}”</div>' if fv.evidence_snippet else "")
        cL.markdown(f'<div class="vrow">{chip(cls, text)} <span class="fname">{fv.field.replace("_"," ")}</span> '
                    f'<span class="val">{html.escape(str(fv.extracted_value)) if fv.extracted_value else "—"}</span>'
                    f'<div class="reason">{html.escape(fv.reason)}</div>{ev}</div>', unsafe_allow_html=True)
        if fv.alternatives and cR.button(f"Use “{fv.alternatives[0]}”", key=f"ap_{token}_{fv.field}"):
            st.session_state["_pending_apply"] = (f"{token}:{fv.field}", fv.alternatives[0])
            st.rerun()
    verified_n = sum(1 for fv in vreport.fields if fv.status == VERIFIED)
    if not attention:
        st.caption("All extracted fields passed independent checks.")
    elif verified_n:
        st.caption(f"✓ {verified_n} other field(s) matched the document text or reconciled arithmetically.")

    # Verification status (one of the four allowed; never a payment authorisation)
    failed = [fv for fv in vreport.fields if fv.status == FAILED]
    needs = [fv for fv in vreport.fields if fv.status == NEEDS_REVIEW]
    errors = [f for f in report.flags if f.level == "error"]
    warnings = [f for f in report.flags if f.level == "warning"]
    hard = bool(errors) or bool(failed)
    safe = not hard and not (bool(warnings) or bool(needs))
    is_dup = any("DUPLICATE" in f.message.upper() for f in report.flags)
    status_label = "POTENTIAL DUPLICATE" if is_dup else ("VERIFIED" if safe else "NEEDS REVIEW")

    st.markdown("---")
    if status_label == "VERIFIED":
        st.markdown('<div class="verdict ok"><h3>✅ Verified</h3>'
                    '<span class="muted">All validation and verification checks passed. '
                    'This is a verification result, not a payment authorisation.</span></div>',
                    unsafe_allow_html=True)
    else:
        rows = ""
        for fv in failed:
            alt = f" → document shows '{fv.alternatives[0]}'" if fv.alternatives else ""
            rows += f'<div class="flag">🔴 {html.escape(fv.field.replace("_"," "))}: {html.escape(fv.reason)}{html.escape(alt)}</div>'
        for f in errors:
            rows += f'<div class="flag">🔴 {html.escape(f.message)}</div>'
        for fv in needs:
            rows += f'<div class="flag">🟠 {html.escape(fv.field.replace("_"," "))}: {html.escape(fv.reason)}</div>'
        for f in warnings:
            rows += f'<div class="flag">🟠 {html.escape(f.message)}</div>'
        if status_label == "POTENTIAL DUPLICATE":
            cls, head = "bad", "🚩 Potential Duplicate"
        else:
            cls, head = ("bad" if hard else "warn"), "⚠️ Needs Review"
        st.markdown(f'<div class="verdict {cls}"><h3>{head}</h3>{rows}</div>', unsafe_allow_html=True)

    with st.expander("Validation checklist", expanded=(status_label != "VERIFIED")):
        for c, name, detail in build_checklist(edited, report, vreport):
            st.markdown(f'{chip(c, STATUS_CHIP_TEXT[c])} **{name}** — '
                        f'<span class="muted">{html.escape(detail)}</span>', unsafe_allow_html=True)

    # Save corrections to records (no approval / reviewer workflow)
    st.markdown("---")
    corrections = [{"field": k, "from": getattr(original, k), "to": getattr(edited, k)}
                   for k in FIELD_KEYS
                   if (str(getattr(original, k)) if getattr(original, k) is not None else None)
                   != (str(getattr(edited, k)) if getattr(edited, k) is not None else None)]
    note = st.text_input("Note — reason for any corrections (saved to the log)", "") if (corrections or not safe) else ""

    c1, c2 = st.columns([1, 1])
    if c1.button("💾 Save to records", type="primary"):
        db.save_invoice({
            "filename": filename, "mime": cur["mime"],
            "vendor_name": edited.vendor_name, "invoice_number": edited.invoice_number,
            "invoice_date": edited.invoice_date, "due_date": edited.due_date,
            "currency": edited.currency, "subtotal": edited.subtotal, "tax": edited.tax,
            "total": edited.total, "status": status_label, "fingerprint": invoice_fingerprint(edited),
            "ai_json": db.dumps(original.model_dump(exclude={"field_evidence"})),
            "final_json": db.dumps(edited.model_dump(exclude={"field_evidence"})),
            "verification_json": db.dumps({fv.field: fv.status for fv in vreport.fields} | {"method": vreport.method}),
            "corrections_json": db.dumps(corrections), "correction_reason": note or None})
        fp = invoice_fingerprint(edited)
        if fp:
            st.session_state.setdefault("seen_session", {})[fp] = f"{edited.vendor_name} #{edited.invoice_number}"
        st.success(f"Saved to records as {status_label}. A re-upload will now be flagged as a duplicate.")
    flat = edited.model_dump(exclude={"field_evidence"})
    flat.pop("line_items", None)
    c2.download_button("⬇️ Download CSV", pd.DataFrame([flat | {"status": status_label}]).to_csv(index=False),
                       file_name=f"{(edited.invoice_number or 'invoice')}.csv", mime="text/csv")


STATUS_CHIP_TEXT = {"ok": "PASS", "warn": "WARN", "bad": "FAIL", "na": "N/A"}


# ===========================================================================
# HISTORY
# ===========================================================================
def page_history():
    top("Invoice History", "Home / Invoice History")
    c1, c2 = st.columns([3, 1])
    search = c1.text_input("Search vendor, invoice number or filename", "")
    status = c2.selectbox("Status", ["All", "VERIFIED", "NEEDS REVIEW", "POTENTIAL DUPLICATE"])
    rows = db.all_invoices(search, status)
    if not rows:
        st.markdown('<div class="card">No matching invoices.</div>', unsafe_allow_html=True)
        return
    df = pd.DataFrame([{
        "Invoice #": r["invoice_number"], "Vendor": r["vendor_name"], "Date": r["invoice_date"],
        "Amount": r["total"], "Currency": r["currency"],
        "Processed": r["created_at"][:16].replace("T", " "), "Status": r["status"],
    } for r in rows])
    st.dataframe(df, use_container_width=True, hide_index=True)
    st.caption(f"{len(rows)} invoice(s).")


# ===========================================================================
# VERIFICATION LOGS
# ===========================================================================
def page_logs():
    top("Verification Logs", "Home / Verification Logs")
    search = st.text_input("Search logs", "")
    rows = db.all_invoices(search)
    if not rows:
        st.markdown('<div class="card">No log entries yet.</div>', unsafe_allow_html=True)
        return
    for r in rows:
        cls, label = BADGE.get(r["status"], ("na", r["status"]))
        with st.expander(f"{r['created_at'][:16].replace('T',' ')} · {r['vendor_name']} "
                         f"#{r['invoice_number']} · {label}"):
            corrections = json.loads(r["corrections_json"] or "[]")
            st.markdown(chip(cls, label), unsafe_allow_html=True)
            if corrections:
                st.markdown("**Corrections (AI → verified):**")
                for cc in corrections:
                    st.write(f"- `{cc['field']}`: {cc['from']} → **{cc['to']}**")
            else:
                st.caption("No fields were changed from the AI extraction.")
            st.markdown("**Field verification:**")
            st.json(json.loads(r["verification_json"] or "{}"))
            if r["correction_reason"]:
                st.write(f"**Reason for corrections:** {r['correction_reason']}")


# --- router ----------------------------------------------------------------
{"Dashboard": page_dashboard, "Upload & Process": page_upload,
 "Invoice History": page_history, "Verification Logs": page_logs}.get(page, page_dashboard)()
