"""SQLite persistence for processed invoices, corrections and the audit trail.

One table keeps it simple for a prototype; rich sub-structures (line items, per-field
verification, corrections) are stored as JSON columns. This is what makes duplicate
detection work ACROSS sessions, and what powers the History and Logs pages.

The original uploaded file itself is NOT stored in the DB (only its metadata); a real
deployment would keep it in secure object storage. We keep bytes in session for preview.
"""
from __future__ import annotations

import json
import os
import sqlite3
from datetime import datetime, timezone
from typing import List, Optional

DB_PATH = os.environ.get("INVOICE_DB_PATH", "invoices.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS invoices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    created_at TEXT NOT NULL,
    filename TEXT, mime TEXT,
    vendor_name TEXT, invoice_number TEXT, invoice_date TEXT, due_date TEXT,
    currency TEXT, subtotal REAL, tax REAL, total REAL,
    status TEXT, fingerprint TEXT,
    ai_json TEXT, final_json TEXT, verification_json TEXT, corrections_json TEXT,
    correction_reason TEXT
);
"""


def _conn():
    c = sqlite3.connect(DB_PATH)
    c.row_factory = sqlite3.Row
    return c


def init_db() -> None:
    with _conn() as c:
        c.executescript(_SCHEMA)


def save_invoice(rec: dict) -> int:
    init_db()
    rec = {"created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"), **rec}
    cols = ["created_at", "filename", "mime", "vendor_name", "invoice_number", "invoice_date",
            "due_date", "currency", "subtotal", "tax", "total", "status", "fingerprint",
            "ai_json", "final_json", "verification_json", "corrections_json", "correction_reason"]
    vals = [rec.get(k) for k in cols]
    with _conn() as c:
        cur = c.execute(
            f"INSERT INTO invoices ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals
        )
        return cur.lastrowid


def all_invoices(search: str = "", status: Optional[str] = None) -> List[sqlite3.Row]:
    init_db()
    q = "SELECT * FROM invoices"
    where, args = [], []
    if status and status != "All":
        where.append("status = ?")
        args.append(status)
    if search:
        where.append("(LOWER(vendor_name) LIKE ? OR LOWER(invoice_number) LIKE ? OR LOWER(filename) LIKE ?)")
        s = f"%{search.lower()}%"
        args += [s, s, s]
    if where:
        q += " WHERE " + " AND ".join(where)
    q += " ORDER BY created_at DESC"
    with _conn() as c:
        return c.execute(q, args).fetchall()


def seen_fingerprints() -> dict:
    """fingerprint -> label, for duplicate detection against everything ever saved."""
    init_db()
    with _conn() as c:
        rows = c.execute(
            "SELECT fingerprint, vendor_name, invoice_number FROM invoices WHERE fingerprint IS NOT NULL"
        ).fetchall()
    return {r["fingerprint"]: f"{r['vendor_name']} #{r['invoice_number']}" for r in rows}


def stats() -> dict:
    init_db()
    with _conn() as c:
        rows = c.execute("SELECT status, COUNT(*) n FROM invoices GROUP BY status").fetchall()
    by = {r["status"]: r["n"] for r in rows}
    return {
        "total": sum(by.values()),
        "verified": by.get("VERIFIED", 0),
        "needs_review": by.get("NEEDS REVIEW", 0),
        "duplicates": by.get("POTENTIAL DUPLICATE", 0),
    }


def dumps(obj) -> str:
    return json.dumps(obj, default=str)
