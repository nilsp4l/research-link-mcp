"""Turning LaTeX and free text into comparable titles, names and identifiers."""

from __future__ import annotations

import re
import unicodedata

from pylatexenc.latex2text import (
    LatexNodes2Text,
    MacroTextSpec,
    get_default_latex_context_db,
)
from pylatexenc.latexwalker import get_default_latex_context_db as walker_db
from pylatexenc.macrospec import MacroSpec


def _converter() -> tuple[LatexNodes2Text, object]:
    """pylatexenc, extended by what bibliographies use. An unknown command leaves its name, not a gap."""
    second = {"bibinfo": "{{", "bibfield": "{{"}
    inner = {name: "{" for name in ("bibnamefont", "bibfnamefont", "natexlab", "enquote", "mbox", "protect")}
    nothing = {"newblock": "", "BibitemOpen": "", "bibAnnoteFile": "{{", "BibitemShut": "{", "label": "{", "ref": "{", "eqref": "{", "cref": "{"}
    fonts = ("em", "it", "bf", "sc", "sl", "sf", "tt", "rm", "bfseries", "itshape", "scshape", "slshape", "normalfont", "par", "small")
    nothing |= {name: "" for name in fonts}
    parse, show = walker_db(), get_default_latex_context_db()
    macros = second | inner | nothing | {"cite": "*[[{", "citep": "*[[{", "citet": "*[[{"}
    parse.add_context_category("bib", prepend=True, macros=[MacroSpec(n, args_parser=a) for n, a in macros.items()])
    specs = [MacroTextSpec(n, "%(2)s") for n in second] + [MacroTextSpec(n, "%s") for n in inner]
    specs += [MacroTextSpec(n, discard=True) for n in nothing] + [MacroTextSpec(n, "[%(4)s]") for n in ("cite", "citep", "citet")]
    show.add_context_category("bib", prepend=True, macros=specs)
    show.set_unknown_macro_spec(MacroTextSpec("", simplify_repl=lambda node, l2tobj: f" {node.macroname} "))
    return LatexNodes2Text(latex_context=show, math_mode="text"), parse


_L2T, _PARSE = _converter()


def plain(s: str) -> str:
    """Readable text from LaTeX, for searching and comparing. Quotes always come from the original."""
    s = re.sub(r"(?<!\\)([%&#])", r"\\\1", s)
    try:
        s = _L2T.latex_to_text(s, latex_context=_PARSE, tolerant_parsing=True)
    except Exception:  # pylatexenc fails in many ways on broken input
        s = re.sub(r"\\([A-Za-z]+|.)|[{}$]", lambda m: f" {m[1] or ''} ", s)
    return re.sub(r"\s+", " ", s).strip()


# Letters that Unicode does not decompose into base letter plus accent.
_FOLD = str.maketrans({"ß": "ss", "ø": "o", "ł": "l", "æ": "ae", "œ": "oe", "đ": "d", "ð": "d", "þ": "th", "ı": "i"})


def fold(s: str) -> str:
    """Lower case without accents, punctuation kept."""
    s = unicodedata.normalize("NFKD", s.lower().translate(_FOLD))
    return "".join(c for c in s if not unicodedata.combining(c))


def norm(s: str) -> str:
    """Words only, for comparing titles."""
    return " ".join(re.findall(r"\w+", fold(s).replace("_", " ")))


# --- identifiers -----------------------------------------------------------------------------------------------

_ARCHIVES = (
    "acc-phys|adap-org|alg-geom|ao-sci|astro-ph|atom-ph|bayes-an|chao-dyn|chem-ph|cmp-lg|comp-gas|cond-mat|cs|dg-ga"
    "|funct-an|gr-qc|hep-ex|hep-lat|hep-ph|hep-th|math-ph|math|mtrl-th|nlin|nucl-ex|nucl-th|patt-sol|physics|plasm-ph"
    "|q-alg|q-bio|quant-ph|solv-int|supr-con"
)
_OLD_ARXIV = re.compile(rf"(?<![\w-])({_ARCHIVES})(?:\.[A-Za-z]{{2}})?/(\d{{7}})(v\d+)?(?!\d)")
_NEW_ARXIV = r"(\d{4}\.\d{4,5})(v\d+)?(?!\d)"
_NEW_ARXIV_IN_TEXT = re.compile(r"(?i)(?:arxiv|corr|abs|eprint)[^\d]{0,20}" + _NEW_ARXIV)
# Old Wiley DOIs look like 10.1002/1099-0992(200007/08)30:4<517::AID-EJSP4>3.0.CO;2-N
_DOI = re.compile(r"(?i)\b10\.\d{4,9}/[^\s{}\"<>,;|]+<[^\s<>]+>[^\s{}\"<>,|]+|\b10\.\d{4,9}/[^\s{}\"<>,;|]+")


def find_arxiv(s: str) -> tuple[str, str | None] | None:
    """First arXiv ID in a text as (id without version, version)."""
    m = _OLD_ARXIV.search(s)
    if m:
        return f"{m[1]}/{m[2]}", m[3]
    m = _NEW_ARXIV_IN_TEXT.search(s) or re.fullmatch(r"\s*" + _NEW_ARXIV + r"\s*", s)
    return (m[1], m[2]) if m else None


def find_doi(s: str) -> str | None:
    m = _DOI.search(s.replace("\\_", "_").replace("\\", ""))
    if not m:
        return None
    doi = m[0].rstrip(".:'")
    while doi and doi[-1] in ")]" and doi.count(")") + doi.count("]") > doi.count("(") + doi.count("["):
        doi = doi[:-1].rstrip(".")
    return doi.lower()


def identifiers(s: str) -> dict[str, str]:
    """DOI and arXiv ID in a text. A DOI issued by arXiv counts as the arXiv ID."""
    found: dict[str, str] = {}
    doi = find_doi(s)
    if doi and doi.startswith("10.48550/arxiv."):
        found["arxiv"] = re.sub(r"v\d+$", "", doi.removeprefix("10.48550/arxiv."))
    elif doi:
        found["doi"] = doi
    arxiv = find_arxiv(s)
    if arxiv:
        found.setdefault("arxiv", arxiv[0])
    return found


# --- authors ---------------------------------------------------------------------------------------------------

_SUFFIX = {"jr", "sr", "ii", "iii", "iv"}


def surname(name: str) -> str:
    """Last word of the family name. Used on both sides of a comparison, so 'van Dam' and 'Dam' agree."""
    if "," in name:
        name = name.split(",")[0]
    words = [w for w in norm(name).split() if w not in _SUFFIX]
    return words[-1] if words else ""


def split_authors(s: str) -> list[str]:
    """Best effort on 'A. Author, B. Author and C. Author' as well as 'Author, A., and Author, B.'."""
    s = re.sub(r"\([^)]*\)|\beds?\b\.?|\bet\s+al\b\.?", " ", plain(s))
    s = re.sub(r"(?<=[a-z])\.(?=\s|$)", "", s.strip(" .,:;"))
    s = re.sub(r"\.(?=[A-Z])", ". ", s)
    out: list[str] = []
    for piece in re.split(r"\s*(?:,|;|&|\band\b)\s*", s):
        piece = piece.strip(" .")
        if not piece:
            continue
        initials = re.fullmatch(r"(?:[A-Z]\.?[\s-]*){1,4}", piece)
        if initials or piece.lower() in _SUFFIX:
            if out and "," not in out[-1]:
                out[-1] = f"{out[-1]}, {piece}"
            continue
        if re.search(r"[^\W\d_]{2}", piece) and len(piece) < 60:
            out.append(piece)
    return out


def find_year(s: str) -> int | None:
    s = _DOI.sub(" ", s)
    s = re.sub(r"https?://\S+", " ", s)
    s = _OLD_ARXIV.sub(" ", s)
    s = re.sub(r"\b\d{4}\.\d{4,5}(v\d+)?", " ", s)
    s = re.sub(r"\b\d+\s*[-–—]+\s*\d+\b", " ", s)
    pattern = r"(1[89]\d\d|20[0-4]\d)"
    in_parentheses = re.findall(r"\([^()]*?\b" + pattern + r"[a-z]?\s*\)", s)
    years = in_parentheses or re.findall(r"(?<!\d)" + pattern + r"(?!\d)", s)
    return int(years[-1]) if years else None
