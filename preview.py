"""Document preview rendering. Never modifies the original uploaded bytes.

PDF pages are rasterised to PNG for display (with zoom + page navigation); images are
shown as-is with optional zoom/rotate. We only ever READ the original file.
"""
from __future__ import annotations

import io
from typing import Optional

try:
    import fitz  # PyMuPDF
except Exception:  # pragma: no cover
    fitz = None

try:
    from PIL import Image
except Exception:  # pragma: no cover
    Image = None


def is_pdf(mime: str) -> bool:
    return mime == "application/pdf"


def pdf_page_count(file_bytes: bytes) -> int:
    if fitz is None:
        return 0
    try:
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            return doc.page_count
    except Exception:
        return 0


def render_pdf_page(file_bytes: bytes, page_index: int = 0, zoom: float = 1.4) -> Optional[bytes]:
    """Return PNG bytes of one PDF page, or None if it can't be rendered."""
    if fitz is None:
        return None
    try:
        with fitz.open(stream=file_bytes, filetype="pdf") as doc:
            page_index = max(0, min(page_index, doc.page_count - 1))
            pix = doc[page_index].get_pixmap(matrix=fitz.Matrix(zoom, zoom))
            return pix.tobytes("png")
    except Exception:
        return None


def rotate_image(file_bytes: bytes, degrees: int = 0) -> bytes:
    """Return image bytes rotated by `degrees` (0/90/180/270). Original is untouched."""
    if Image is None or degrees % 360 == 0:
        return file_bytes
    try:
        img = Image.open(io.BytesIO(file_bytes))
        out = io.BytesIO()
        img.rotate(-degrees, expand=True).save(out, format="PNG")
        return out.getvalue()
    except Exception:
        return file_bytes
