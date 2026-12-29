"""Reading bibliographies: \\bibitem, biblatex .bbl, amsrefs, .bib and plain reference lists."""

from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field

from pybtex import errors
from pybtex.database.input import bibtex
from pybtex.exceptions import PybtexError

from . import text

errors.set_strict_mode(False)  # a broken entry in a .bib file must not hide the others


@dataclass
class Entry:
    key: str
    raw: str
    title: str | None = None
    title_sure: bool = False  # the format marks the title, it is not a guess
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    ids: dict[str, str] = field(default_factory=dict)
    venue: str | None = None


def read_group(s: str, i: int, pair: str = "{}") -> tuple[str, int] | None:
    """Content of the balanced group that starts at or after i, and the position behind it."""
    while i < len(s) and s[i].isspace():
        i += 1
    if i >= len(s) or s[i] != pair[0]:
        return None
    depth, start = 0, i + 1
    while i < len(s):
        if s[i] == "\\":
            i += 2
            continue
        if s[i] == pair[0]:
            depth += 1
        elif s[i] == pair[1]:
            depth -= 1
            if depth == 0:
                return s[start:i], i + 1
        i += 1
    return None


def _clean_title(s: str) -> str:
    return text.plain(s).strip(" .,;:“”\"'")


_VENUE = re.compile(
    r"(?i)\b(j|journal|proc|proceedings|trans|transactions|ann|annals|lett|letters|bull|bulletin|acta|comm|commun"
    r"|communications|math|arch|archive|rev|review|symposium|conference|lecture notes|siam|ieee|acm|arxiv|corr|preprint"
    r"|university|press|springer|phd|thesis)\b"
)
_EMPH = re.compile(r"\\(?:emph|textit|textsl)\s*(?=\{)|\{\s*\\(?:em|it|sl|itshape|slshape)(?![A-Za-z])")


def _from_emphasis(raw: str) -> tuple[str, bool, int] | None:
    """Title from the first emphasised part. Some styles emphasise the journal instead, those are only a guess."""
    m = _EMPH.search(raw)
    if not m:
        return None
    if m[0].startswith("{"):
        group = read_group(raw, m.start())
        content = re.sub(r"^\s*\\[a-z]+", "", group[0]) if group else ""
    else:
        group = read_group(raw, m.end())
        content = group[0] if group else ""
    title = _clean_title(content)
    if not group or not title:
        return None
    before = text.plain(raw[: m.start()])
    after = text.plain(raw[group[1] :]).strip(" .,;")
    venue_like = bool(_VENUE.search(title)) and (len(title.split()) <= 5 or not after or after[0].isdigit())
    # 'Authors. Long title. \emph{Journal}': more text in front than author names need.
    before_is_authors = len(before) < 400 and not re.search(r"[.,:]\s+[A-Z][a-z]+(\s+[a-z]+){2,}", before)
    return title, before_is_authors and not venue_like, m.start()


_NAMES_THEN_COLON = re.compile(r"([^\W\d_][\w.'’,&\s-]{2,250}):\s+(?=\S)")


def _after_colon(raw: str) -> tuple[str, str] | None:
    """Names and title in 'A. Author, B. Author: Title. Journal ...'."""
    start = re.split(r"\\emph|\\textit|\{\s*\\(?:em|it|sl)\b|\\newblock", raw)[0]
    s = text.plain(start)
    m = _NAMES_THEN_COLON.match(s)
    if not m or re.search(r"\d", m[1]):
        return None
    words = [w for w in re.findall(r"[^\W\d_][\w'’-]*", m[1]) if w not in ("and", "with", "von", "van", "de", "der", "den", "et", "al")]
    if not words or len(words) > 40 or any(w[0].islower() for w in words):
        return None
    title = re.split(r"(?<=[\w)$”])[.,]\s+(?=(?:In\b|Proc|[A-Z][\w.]*\s+[A-Z\d]|\())|[.,]\s*$", s[m.end() :])[0].strip(" .,“”")
    return (m[1], title) if len(title) > 8 and len(title.split()) >= 2 else None


def _guess(raw: str) -> str | None:
    """Longest sentence-like part that is not a list of names or a venue. Only a hint for whoever resolves it."""
    parts = re.split(r"(?<=[a-z\d)”?!])[.,]\s+|:\s+", text.plain(raw))
    parts = [p.strip(' .,“”"') for p in parts]
    good = [p for p in parts if len(re.findall(r"[a-z]{3,}", p)) >= 3 and not _VENUE.search(p)]
    return max(good, key=len) if good else None


def parse_entry(key: str, raw: str) -> Entry:
    raw = raw.strip()
    e = Entry(key=key, raw=raw, ids=text.identifiers(raw), year=text.find_year(raw))
    authors = ""
    info = {}
    for m in re.finditer(r"\\bibinfo\s*\{(\w+)\}", raw):
        group = read_group(raw, m.end())
        if group:
            info.setdefault(m[1], []).append(group[0])
    blocks = [b for b in re.split(r"\\newblock\b", raw) if b.strip()]
    quoted = re.search(r"``(.+?)''|“(.+?)”|(?<!\\)\"([^\"]{8,}?)(?<!\\)\"", raw, re.S)
    if info.get("title"):
        e.title, e.title_sure = _clean_title(info["title"][0]), True
        authors = " and ".join(info.get("author", []))
    elif quoted:
        e.title, e.title_sure = _clean_title(next(g for g in quoted.groups() if g)), True
        authors = raw[: quoted.start()]
    elif len(blocks) >= 3 or (len(blocks) == 2 and len(_clean_title(blocks[1])) > 12):
        e.title, e.title_sure = _clean_title(blocks[1]), True
        authors = blocks[0]
        e.venue = text.plain(" ".join(blocks[2:])) or None
    elif colon := _after_colon(raw):
        authors, e.title = colon
        # Without markup it is unclear where the title ends, except in front of an emphasised journal.
        e.title_sure = bool(_EMPH.search(raw))
    elif emphasised := _from_emphasis(raw):
        e.title, e.title_sure, at = emphasised
        authors = raw[:at]
        if not e.title_sure:
            e.title, authors = _guess(raw), ""
    if not e.title:
        e.title, e.title_sure = _guess(raw), False
    if not authors and e.title:
        at = text.plain(raw).find(e.title)
        authors = text.plain(raw)[:at] if at > 0 else ""
    e.authors = text.split_authors(re.sub(r"\(\s*\d{4}[a-z]?\s*\)|\b(1[89]|20)\d\d[a-z]?\b", " ", authors))[:60]
    return e


def _from_fields(key: str, raw: str, f: dict[str, str], authors: list[str]) -> Entry:
    title = _clean_title(f.get("title", "")) or None
    if title and f.get("subtitle"):
        title += ": " + _clean_title(f["subtitle"])
    ids = text.identifiers(" ".join(f.get(k, "") for k in ("doi", "url", "eprint", "journal", "note", "volume")))
    if f.get("eprint") and "arxiv" not in ids:
        found = text.find_arxiv(f["eprint"]) or text.find_arxiv(f"{f.get('primaryclass', '')}/{f['eprint']}")
        if found:
            ids["arxiv"] = found[0]
    year = text.find_year(f.get("year") or f.get("date") or f.get("labelyear") or "")
    venue = f.get("journal") or f.get("journaltitle") or f.get("booktitle") or f.get("publisher")
    return Entry(key, raw.strip(), title, bool(title), authors, year, ids, text.plain(venue) if venue else None)


def parse_bibitems(s: str) -> list[Entry]:
    out = []
    starts = list(re.finditer(r"\\bibitem(?![A-Za-z])", s))
    for n, m in enumerate(starts):
        i = m.end()
        label = read_group(s, i, "[]")
        if label:
            i = label[1]
        key = read_group(s, i)
        if not key:
            continue
        end = starts[n + 1].start() if n + 1 < len(starts) else len(s)
        raw = s[key[1] : end].split("\\end{thebibliography}")[0]
        raw = re.sub(r"\\(?:BibitemOpen|BibitemShut\s*\{[^}]*\}|bibAnnoteFile\S*|EOS|providecommand.*)", " ", raw)
        if raw.strip():
            out.append(parse_entry(key[0].strip(), raw))
    return out


def parse_biblatex(s: str) -> list[Entry]:
    out = {}
    for m in re.finditer(r"\\entry\{([^}]*)\}\{[^}]*\}(.*?)\\endentry", s, re.S):
        key, body = m[1], m[2]
        f: dict[str, str] = {}
        for x in re.finditer(r"\\(?:(?:field|strng)\{(\w+)\}|list\{(\w+)\}\{\d+\})", body):
            group = read_group(body, x.end())
            if group:
                f.setdefault(x[1] or x[2], group[0])
        for x in re.finditer(r"\\verb\{(\w+)\}\s*\\verb (.*?)\s*\\endverb", body, re.S):
            f[x[1]] = x[2]
        authors = []
        names = re.search(r"\\name\{(?:author|editor)\}\{\d+\}\{[^}]*\}", body)
        group = read_group(body, names.end()) if names else None
        for x in re.finditer(r"family=(?=\{)", group[0] if group else ""):
            family = read_group(group[0], x.end())
            given = re.match(r"[^=]*?(?:familyi=\{[^}]*\},?\s*)?given=(?=\{)", group[0][family[1] :], re.S)
            first = read_group(group[0], family[1] + given.end()) if given else None
            authors.append(text.plain(family[0]) + (", " + text.plain(first[0]) if first else ""))
        shown = f"{'; '.join(authors)}. {f.get('title', '')}. {f.get('journaltitle') or f.get('booktitle') or ''} "
        shown += f.get("year") or f.get("labelyear") or ""
        out.setdefault(key, _from_fields(key, text.plain(shown), f, authors))
    return list(out.values())


def parse_bibtex(s: str, wanted: set[str] | None = None) -> list[Entry]:
    try:
        entries = bibtex.Parser(wanted_entries=wanted).parse_string(s).entries.values()
    except (PybtexError, ValueError):
        return []
    out = []
    for e in entries:
        f = {k.lower(): v for k, v in e.fields.items()}
        people = [str(p) for p in e.persons.get("author") or e.persons.get("editor") or [] if str(p) != "others"]
        people += [v for k, v in f.items() if re.fullmatch(r"author\d+", k)]
        raw = f"{' and '.join(people)}. " + ". ".join(v for k, v in f.items() if k not in ("abstract", "keywords", "file"))
        out.append(_from_fields(e.key, text.plain(raw), f, [text.plain(p) for p in people]))
    return out


def parse_amsrefs(s: str) -> list[Entry]:
    """\\bib{key}{type}{fields} is BibTeX in other clothes, except that every author is a field of its own."""
    out = []
    for m in re.finditer(r"\\bib\s*(?=\{)", s):
        key = read_group(s, m.end())
        kind = read_group(s, key[1]) if key else None
        body = read_group(s, kind[1]) if kind else None
        if body:
            count = itertools.count(1)
            fields = re.sub(r"\bauthor\s*=", lambda _, count=count: f"author{next(count)} =", body[0])
            out += parse_bibtex(f"@{kind[0]}{{{key[0]},{fields}}}")
    return out


_LIST_HEADING = re.compile(r"(?im)^[ \t]*(?:\d+\.?\s+)?(references|bibliography|literature cited|works cited|literature)[ \t:.]*$")
_LABEL = r"\[[A-Za-z][\w+*.' -]{0,14}\]|\[\d{1,3}\]"


def split_reference_text(s: str) -> list[Entry]:
    """References from plain text, after the last 'References' heading."""
    headings = list(_LIST_HEADING.finditer(s))
    if not headings:
        return []
    tail = s[headings[-1].end() :]
    for pattern in (rf"(?m)^[ \t]*({_LABEL})\s", r"(?m)^[ \t]*(\d{1,3}\.)\s+(?=\S)"):
        marks = list(re.finditer(pattern, tail))
        if pattern.endswith(r"(?=\S)"):  # '12.' also starts lines inside an entry, so keep only 1, 2, 3, ...
            kept, want = [], 1
            for m in marks:
                if int(m[1][:-1]) == want:
                    kept.append(m)
                    want += 1
            marks = kept
        if len(marks) >= 2:
            break
    else:
        return []
    out = []
    for n, m in enumerate(marks):
        raw = tail[m.end() : marks[n + 1].start() if n + 1 < len(marks) else len(tail)]
        raw = re.split(r"\n\s*\n\s*(?=(?:Appendix|[A-Z]\s+[A-Z][a-z]+)\b)", raw)[0][:1500]
        raw = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", re.sub(r"\ufffe\n?", "-\n", raw))
        out.append(parse_entry(m[1].strip("[]."), re.sub(r"\s+", " ", raw)))
    return out
