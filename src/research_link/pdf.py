"""Reading a paper from a PDF. Formulas are only as good as the text layer, so LaTeX source is preferred."""

from __future__ import annotations

import re
import threading

import pypdfium2

from . import bib
from .latex import Document, Section

_lock = threading.Lock()  # PDFium is not thread-safe


def parse(data: bytes) -> Document:
    with _lock:
        try:
            pdf = pypdfium2.PdfDocument(data)
        except pypdfium2.PdfiumError as e:
            raise ValueError(f"cannot read this PDF: {e}") from e
        try:
            title = (pdf.get_metadata_dict().get("Title") or "").strip() or None
            pages = []
            for page in pdf:
                textpage = page.get_textpage()
                pages.append(textpage.get_text_bounded().replace("\r\n", "\n").replace("\r", "\n").replace("\x02", "\ufffe"))
                textpage.close()
                page.close()
        finally:
            pdf.close()
    warnings = []
    if sum(len(p.strip()) for p in pages) < 100 * max(1, len(pages)):
        warnings.append("almost no text layer, this looks like a scan and needs OCR")
    entries = bib.split_reference_text("\n".join(pages))
    if not entries:
        warnings.append("no reference list recognised")
    if title and (len(title) < 8 or re.search(r"(?i)untitled|microsoft word|\.(tex|dvi|docx?|pdf|ps)$", title)):
        title = None
    # Joining hyphenated words helps the search. PDFium marks a line-end hyphen with U+FFFE or U+0002.
    pages = [re.sub(r"(?<=[a-z])(?:-\n|\ufffe\n?)(?=[a-z])", "", p).replace("\ufffe", "-") for p in pages]
    sections = [Section(2, f"p. {n}", f"Page {n}", p) for n, p in enumerate(pages, 1) if p.strip()]
    return Document(title, sections, entries, [], {}, warnings)
