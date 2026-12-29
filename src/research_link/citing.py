"""Formatted reference lists: APA and every other style that CSL has. citeproc-py does the formatting."""

from __future__ import annotations

import html
import re
import warnings

from citeproc import Citation, CitationItem, CitationStylesBibliography, CitationStylesStyle, formatter
from citeproc.source.json import CiteProcJSON
from citeproc_styles import get_style_filepath
from citeproc_styles.errors import StyleNotFoundError

STYLES = {"apa": "apa", "apa7": "apa", "chicago": "chicago-author-date", "mla": "modern-language-association", "harvard": "harvard-cite-them-right"}
_PARTICLE = re.compile(r"(?:van|von|de|der|den|del|della|di|da|do|dos|du|la|le|ten|ter|zu|zur|al|el|bin|ibn)\Z")


class UnknownStyle(ValueError):
    pass


def name(s: str) -> dict[str, str]:
    """'Dam, Wim van' or 'Wim van Dam' as CSL wants it."""
    family, comma, given = (p.strip() for p in s.partition(","))
    if comma:
        return {"family": family, "given": given}
    words = s.split()
    suffix = [words.pop()] if len(words) > 2 and re.fullmatch(r"(?:Jr|Sr)\.?|I{2,3}|IV", words[-1]) else []
    at = len(words) - 1
    while at > 1 and _PARTICLE.match(words[at - 1]):
        at -= 1
    if at < 1:
        return {"literal": s}
    return {"given": " ".join(words[:at]), "family": " ".join(words[at:])} | ({"suffix": suffix[0]} if suffix else {})


def render(items: list[dict], style: str) -> list[dict[str, str]]:
    """Reference and in-text citation for each item, in the order of the reference list."""
    try:
        path = get_style_filepath(STYLES.get(style.lower().strip(), style.lower().strip()))
    except StyleNotFoundError as e:
        raise UnknownStyle(f"there is no citation style “{style}”. Examples: apa, chicago, mla, harvard, ieee, vancouver, nature") from e
    # The formatter writes HTML, so a '<' in a title must not look like a tag.
    items = [{k: v.replace("<", "\ue000") if isinstance(v, str) else v for k, v in i.items()} for i in items]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        bibliography = CitationStylesBibliography(CitationStylesStyle(path, validate=False), CiteProcJSON(items), formatter.html)
        citations = {i["id"]: Citation([CitationItem(i["id"])]) for i in items}
        for c in citations.values():
            bibliography.register(c)
        bibliography.sort()
        references = [_markdown(str(x)) for x in bibliography.bibliography()]
        in_text = {k: _markdown(str(bibliography.cite(c, lambda _: None))) for k, c in citations.items()}
    # citeproc lists the items in this order
    return [{"id": k, "reference": r, "in_text": in_text[k]} for k, r in zip(bibliography.keys, references, strict=True)]


def _markdown(s: str) -> str:
    s = re.sub(r"</?i>", "*", re.sub(r"</?b>", "**", s))
    s = html.unescape(re.sub(r"<[^>]+>", "", s)).replace("ArXiv:", "arXiv:").replace("\ue000", "<")
    s = re.sub(r"([?!])(\*?)\.(?=\s|$)", r"\1\2", s)
    return re.sub(r"^(\[\d+\])(?=\S)", r"\1 ", s).strip()
