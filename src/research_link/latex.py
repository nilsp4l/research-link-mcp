"""Reading a paper from its LaTeX source, in memory. Nothing from the archive is executed or unpacked to disk."""

from __future__ import annotations

import gzip
import io
import posixpath
import re
import tarfile
import zlib
from dataclasses import dataclass, field

from . import bib, text

MAX_UNPACKED = 200 * 1024 * 1024
WANTED = (".tex", ".ltx", ".bbl", ".bib", ".tikz", ".txt")


@dataclass
class Section:
    level: int
    number: str
    title: str
    body: str


@dataclass
class Citation:
    key: str
    section: int  # index into Document.sections
    context: str


@dataclass
class Document:
    title: str | None
    sections: list[Section]
    entries: list[bib.Entry]
    citations: list[Citation]
    macros: dict[str, str] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _decode(b: bytes) -> str:
    for encoding in ("utf-8", "latin-1"):
        try:
            return b.decode(encoding).replace("\r\n", "\n").replace("\r", "\n")
        except UnicodeDecodeError:
            continue
    raise AssertionError("latin-1 decodes everything")


def unpack(data: bytes) -> dict[str, str]:
    """Text files of an arXiv source: a tar, a gzipped tar or a single gzipped file."""
    if data[:2] == b"\x1f\x8b":
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as g:
                data = g.read(MAX_UNPACKED + 1)
        except (OSError, EOFError, zlib.error) as e:
            raise ValueError(f"the source archive is damaged: {e}") from e
        if len(data) > MAX_UNPACKED:
            raise ValueError("the source archive is too large")
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as tar:
            return {posixpath.normpath(m.name): _decode(tar.extractfile(m).read()) for m in tar if m.isfile() and m.name.lower().endswith(WANTED)}
    except tarfile.ReadError:
        return {"main.tex": _decode(data)}


def strip_comments(s: str) -> str:
    s = re.sub(r"(?m)^[ \t]*%.*\n?", "", s)
    s = re.sub(r"(?m)(?<!\\)((?:\\\\)*)%.*$", r"\1", s)
    s = re.sub(r"\\begin\{comment\}.*?\\end\{comment\}", "", s, flags=re.S)
    return re.sub(r"\\iffalse\b.*?\\fi\b", "", s, flags=re.S)


_INPUT = re.compile(r"\\(?:sub)?import\*?\s*\{([^}]*)\}\s*\{([^}]+)\}|\\(?:input|include|subfile)\s*\{([^}]+)\}|\\input\s+([^\s\\{}]+)")


def flatten(files: dict[str, str], name: str, missing: list[str], parents: tuple[str, ...] = ()) -> str:
    base = posixpath.dirname(name)

    def load(m: re.Match[str]) -> str:
        target = posixpath.join(m[1], m[2]) if m[2] else (m[3] or m[4])
        target = target.strip().strip('"')
        for candidate in (target, target + ".tex", posixpath.join(base, target), posixpath.join(base, target + ".tex")):
            candidate = posixpath.normpath(candidate)
            if candidate == name or candidate in parents:
                return " "
            if candidate in files:
                return "\n" + flatten(files, candidate, missing, (*parents, name)) + "\n"
        if not target.lower().endswith((".sty", ".cls", ".def", ".cfg", ".pdf_tex", ".pstex_t")):
            missing.append(target)
        return " "

    return _INPUT.sub(load, strip_comments(files[name]))


def _main_file(files: dict[str, str]) -> str:
    tex = [n for n in files if n.lower().endswith((".tex", ".ltx", ".txt"))]
    roots = [n for n in tex if re.search(r"(?m)^[^%\n]*\\document(?:class|style)", files[n])]
    roots = [n for n in roots if "\\begin{document}" in files[n]] or roots or tex
    if not roots:
        raise ValueError("no TeX file in the source archive")
    # Several roots (a supplement, a response letter): the longest document is the paper.
    return max(roots, key=lambda n: len(flatten(files, n, [])))


_MACRO = re.compile(
    r"\\(?:(?:re)?newcommand|providecommand|DeclareRobustCommand|DeclareMathOperator|DeclarePairedDelimiter)\*?\s*"
    r"(?:\{\s*\\([A-Za-z]+)\s*\}|\\([A-Za-z]+))|\\(?:def|let)\s*\\([A-Za-z]+)"
)


def macros(s: str) -> dict[str, str]:
    """Definitions of the authors' own commands, so that formulas stay readable out of context."""
    out = {}
    for m in _MACRO.finditer(s):
        i = m.end()
        if m[0].startswith("\\let"):
            end = re.compile(r"\s*=?\s*\\[A-Za-z]+").match(s, i)
            i = end.end() if end else i
        else:
            while option := re.compile(r"\s*\[[^\]]*\]|\s*#\d").match(s, i):
                i = option.end()
            for _ in range(2 if "PairedDelimiter" in m[0] else 1):
                group = bib.read_group(s, i)
                i = group[1] if group else i
        definition = re.sub(r"\s+", " ", s[m.start() : i])
        if len(definition) < 600:
            out[m[1] or m[2] or m[3]] = definition
    return out


_HEADING = re.compile(r"\\(part|chapter|section|subsection|subsubsection)(\*?)(?![A-Za-z])|\\(appendix)(?![A-Za-z])")
_LEVEL = {"part": 0, "chapter": 1, "section": 2, "subsection": 3, "subsubsection": 4}


def split_sections(body: str) -> list[Section]:
    heads = []
    for m in _HEADING.finditer(body):
        if m[3]:
            heads.append((m.start(), m.end(), None, "", ""))
            continue
        i = m.end()
        short = bib.read_group(body, i, "[]")
        group = bib.read_group(body, short[1] if short else i)
        if group:
            heads.append((m.start(), group[1], m[1], m[2], text.plain(group[0])))
    has_chapters = any(h[2] == "chapter" for h in heads)
    counters, appendix = [0] * 5, False
    out = [Section(2, "", "Front matter", body[: heads[0][0]] if heads else body)]
    for n, (_, end, kind, star, title) in enumerate(heads):
        content = body[end : heads[n + 1][0] if n + 1 < len(heads) else len(body)]
        if kind is None:
            appendix, counters = True, [counters[0], 0, 0, 0, 0]
            if len(content.strip()) > 200:
                out.append(Section(2, "", "Appendix", content))
            continue
        level, number = _LEVEL[kind], ""
        if not star:
            counters[level] += 1
            counters[level + 1 :] = [0] * (4 - level)
            first = 1 if has_chapters else 2
            if kind == "part":
                number = f"Part {counters[0]}"
            else:
                parts = [str(c) for c in counters[first : level + 1]]
                if appendix and counters[first]:
                    parts[0] = chr(64 + min(counters[first], 26))
                number = ".".join(parts)
        out.append(Section(level, number, title, content))
    return [s for s in out if s.title != "Front matter" or s.body.strip()]


def _sentence(body: str, start: int, end: int) -> str:
    """The sentence around a citation, in the original LaTeX."""
    left = body[max(0, start - 500) : start]
    right = body[end : end + 400]
    breaks = list(re.finditer(r"\n\s*\n|(?<=[a-z)\]}$])[.?!]\s+(?=[A-Z\\$])", left))
    if breaks:
        left = left[breaks[-1].end() :]
    stop = re.search(r"\n\s*\n|[.?!](?=\s|$)", right)
    if stop:
        right = right[: stop.end()]
    return re.sub(r"\s+", " ", left + body[start:end] + right).strip()


_CITE = re.compile(r"\\(?!nocite)[A-Za-z]*cite[A-Za-z]*\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}]+)\}")


def parse(files: dict[str, str]) -> Document:
    main = _main_file(files)
    missing: list[str] = []
    full = flatten(files, main, missing)
    warnings = [f"included file is not in the source: {n}" for n in sorted(set(missing))[:10]]
    _, begin, body = full.partition("\\begin{document}")
    if not begin:
        body = full
    body = body.split("\\end{document}")[0]

    title = None
    if m := re.search(r"\\(?:title|icmltitle|Title)(?![A-Za-z])", full):
        short = bib.read_group(full, m.end(), "[]")
        group = bib.read_group(full, short[1] if short else m.end())
        if group:
            title = text.plain(re.sub(r"\\(?:thanks|footnote)\s*\{.*", "", group[0], flags=re.S)) or None

    entries = bib.parse_bibitems(body) or bib.parse_amsrefs(body)
    text_body = re.sub(r"\\begin\{thebibliography\}.*?(\\end\{thebibliography\}|$)", "", body, flags=re.S)
    text_body = re.sub(r"\\begin\{biblist\*?\}.*?(\\end\{biblist\*?\}|$)", "", text_body, flags=re.S)
    if not entries:
        stem = re.sub(r"\.\w+$", ".bbl", main)
        bbls = [stem] if stem in files else sorted((n for n in files if n.endswith(".bbl")), key=lambda n: -len(files[n]))
        for name in bbls:
            entries = bib.parse_bibitems(strip_comments(files[name])) or bib.parse_biblatex(files[name])
            if entries:
                break
    if not entries:
        wanted = {k.strip() for m in re.finditer(r"\\[A-Za-z]*cite[A-Za-z]*\*?\s*(?:\[[^\]]*\]\s*){0,2}\{([^{}]+)\}", body) for k in m[1].split(",")}
        found = {e.key: e for n in files if n.endswith(".bib") for e in bib.parse_bibtex(files[n], None if "*" in wanted else wanted)}
        entries = list(found.values())
    if not entries:
        # A list typed by hand: paragraphs that start with a label in brackets.
        lines = re.sub(r"\\(?:par|smallskip|medskip|bigskip|noindent|item|newline|\\)(?![A-Za-z])", "\n", text_body)
        lines = re.sub(r"\n\s+(?=\[)", "\n", re.sub(r"(?m)^\s*[^\n]{0,60}\b(References|Bibliography)\b[^\n]{0,20}$", r"\n\1\n", lines))
        entries = bib.split_reference_text(lines)
        warnings.append("the bibliography is typed by hand, check its references" if entries else "no bibliography found in the source")

    sections = split_sections(text_body)
    citations = [
        Citation(key.strip(), n, _sentence(s.body, m.start(), m.end()))
        for n, s in enumerate(sections)
        for m in _CITE.finditer(s.body)
        for key in m[1].split(",")
    ]
    return Document(title, sections, entries, citations, macros(full), warnings)
