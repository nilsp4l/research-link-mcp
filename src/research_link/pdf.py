"""Reading a paper from a PDF. Formulas are only as good as the text layer, so LaTeX source is preferred."""

from __future__ import annotations

import re
import threading

import pypdfium2

from . import bib, text
from .latex import Citation, Document, Section, sentence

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
    return Document(title, sections, entries, _citations(sections, entries), {}, warnings)


def _citations(sections: list[Section], entries: list[bib.Entry]) -> list[Citation]:
    """Where the text cites an entry: [12], (Smith & Jones, 2010) or Smith and Jones (2010)."""
    marks = []
    names = [(text.surname(e.authors[0]) if e.authors else "", e.year) for e in entries]
    for e, (name, year) in zip(entries, names, strict=True):
        # The same name and year twice cannot be told apart without the letter behind the year.
        if name and year and names.count((name, year)) == 1:
            marks.append((e.key, re.compile(rf"\b{re.escape(name)}\b[^.()\[\]\d]{{0,60}}(?:al\.)?[\s,(]+{year}\b")))
        if re.search(rf"(?m)^[ \t]*\[{re.escape(e.key)}\]", sections[-1].body if sections else ""):
            marks.append((e.key, re.compile(rf"\[(?:[\d,;\s–-]*[,;\s])?{re.escape(e.key)}(?:[,;\s–-][\d,;\s–-]*)?\]")))
    out = []
    for n, s in enumerate(sections):
        body = re.split(r"(?im)^\s*(?:\d+\.?\s+)?(?:references|bibliography)\s*$", s.body)
        folded = text.fold(body[0])
        # Offsets only carry over if folding kept the length.
        source = body[0] if len(folded) == len(body[0]) else folded
        out += [Citation(key, n, sentence(source, m.start(), m.end())) for key, mark in marks for m in list(mark.finditer(folded))[:3]]
        if len(body) > 1:
            break
    return out
