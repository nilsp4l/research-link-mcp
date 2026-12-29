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


YEAR = r"(?:(?:1[89]|20)\d\d[a-z]?|n\.\s?d\.(?:-[a-z])?|in press|forthcoming)"
# (2010).   (2010, May 3).   (1890/1983).
_YEAR_IN_PARENTHESES = re.compile(rf"\((?:\d{{4}}/)?({YEAR})(?:,\s[^()]{{1,40}})?\)[.,:]?(?=\s|$)")
_YEAR_ALONE = re.compile(rf"(?<=[\w.)]\s)({YEAR})\.(?=\s)")
_PARTICLES = set("and et al von van der den de del della di da do dos du la le el ten ter zu zur af av bin ibn y e others of the for on in".split())


def _only_names(s: str) -> bool:
    """People or organisations: every word is capitalised, and no sentence ends inside."""
    s = s.strip()
    if not 2 <= len(s) <= 3000 or not re.match(r"[^\W\d_]", s):
        return False
    s = re.sub(r"\b\d+ (?:others|more)\b|\((?:Eds?|Hrsg|Trans)\.?\)|\b(?:Jr|Sr|Eds?|Dr|St)\.", "", s)
    if re.search(r"[\d:?!“”\"/=]|[^\W\d_]{3,}\.\s+\S", s):
        return False
    words = re.findall(r"[^\W\d_][\w'’-]*", s)
    return bool(words) and all(w[0].isupper() or w in _PARTICLES or re.match(r"[a-z]{1,3}['’-]\w", w) or len(w) == 1 for w in words)


def _first_sentence(s: str) -> str:
    """A title up to its full stop. 'vs.', single initials and numbers like '2.0' do not end it."""
    for m in re.finditer(r"[.?!][”’\"]?(?=\s+(?:[^\sa-z]|(?:ar|bio|med|psy|soc)\w*Xiv|doi|https?:|in\s)|\s*$)", s):
        if not re.search(r"(?:\b[A-Z]|\b(?:vs|vol|no|pp|st|dr|etc|eds?))\.$", s[: m.end()]):
            return s[: m.end()].rstrip(". ")
    return s.strip(" .")


_PERSON = r"(?:[^\W\d_]\.[ -]?)+(?:(?:van|von|de|der|den|di|del|la|le)\s)*[^\W\d_][\w'’-]+(?:\s[^\W\d_][\w'’-]+)?"
_INITIALS_FIRST = re.compile(rf"{_PERSON}(?:(?:,\s(?:and\s|&\s)?|\s(?:and|&)\s){_PERSON})*(?:,?\set al\.?)?,\s(?!{_PERSON}[,.])")


def _author_first(raw: str) -> tuple[str, str] | None:
    """Authors and title of styles that go 'authors, year, title' (APA, ACL) or 'authors. title.' (plainnat, Nature)."""
    s = text.plain(raw)
    # Physics and mathematics: 'K. Appel and W. Haken, Every planar map is four colorable. Journal ...'
    m = _INITIALS_FIRST.match(s)
    if m:
        title = _first_sentence(s[m.end() :])
        if len(title.split()) >= 3 and not (_VENUE.search(title) and len(title.split()) <= 5) and not re.match(r"(?i)in\b|\W", title):
            if len(title) < len(s) - m.end() - 2 and len(title) <= 400 and not re.search(r"\b(?:1[89]|20)\d\d\b", title):
                return m[0], title
    for year in (_YEAR_IN_PARENTHESES, _YEAR_ALONE):
        m = year.search(s, 0, 3000)
        if m and _only_names(s[: m.start()]):
            title = _first_sentence(s[m.end() :].lstrip(' .,“"'))
            break
    else:
        # The names end at the first full stop behind a whole word, or behind the initials after '&'.
        m = re.match(r"(?:.{2,1500}?)(?:(?:&|\band\b)\s[^\W\d_][\w'’ -]+,\s(?:[A-Z]\.[ -]?)+(?=\s?[A-Z][\w-]*[\s:])|\bet al\.|[^\W\d_]{2,}\.(?=\s))", s)
        if not m or not _only_names(m[0].rstrip(".")) or len(m[0].split()) < 2 or not s[m.end() :].strip():
            return None
        rest = s[m.end() :].strip()
        title = _first_sentence(rest)
        if len(title) >= len(rest) - 2:  # nothing behind it, so it may be a venue as well
            return None
    # APA adds the edition or the kind of work: 'Graph theory (2nd ed.)', 'Title [Doctoral dissertation, MIT]'
    title = re.sub(r"\s*(?:\((?:[^()]*\bed\.|Vols?\.[^()]*|pp?\.[^()]*)[^()]*\)|\[[^\[\]]*\])\s*$", "", title).strip(' .,“”"')
    return (s[: m.start()] if m.re in (_YEAR_IN_PARENTHESES, _YEAR_ALONE) else m[0], title) if 4 <= len(title) <= 400 and re.match(r"[\w¿¡$]", title) else None


def _apacite(raw: str) -> str:
    """apacite writes the parts of an entry as commands. Put them back into the order of APA."""
    if "\\APACref" not in raw:
        return raw
    names = re.search(r"\\begin\{APACrefauthors\}(.*?)\\end\{APACrefauthors\}", raw, re.S)
    year = re.search(r"\\APACrefYear(?:MonthDay)?\s*\{([^{}]*)\}", raw)
    title = re.search(r"\\APACref[ab]?title\s*", raw)
    first = read_group(raw, title.end()) if title else None
    second = read_group(raw, first[1]) if first else None
    if not (names and second):
        return raw
    rest = re.sub(r"\\APAC\w+|\\B\w+\b|\\PrintBackRefs\S*|\\CurrentBib|[{}]+", " ", raw[second[1] :])
    who = re.sub(r"\\BBA\b\s*(?:\{\})?", "&", names[1])
    who = re.sub(r"\\BOthers\w*\s*\.?(?:\{\})?", "et al.", who)
    return f"{re.sub(r'[{}]|\\\\B[A-Z]+', ' ', who)} ({year[1] if year else 'n.d.'}). {second[0]}. {rest}"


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
    elif (len(blocks) < 3 or "\\APACref" in raw or _YEAR_IN_PARENTHESES.search(text.plain(blocks[0]))) and (found := _author_first(_apacite(raw))):
        authors, e.title = found
        e.title_sure = True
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


def _labelled(tail: str) -> list[tuple[str, str]]:
    """Entries that start with [12], [ABC99] or 12."""
    for pattern in (rf"(?m)^[ \t]*({_LABEL})\s", r"(?m)^[ \t]*(\d{1,3}\.)\s+(?=\S)"):
        marks = list(re.finditer(pattern, tail))
        if pattern.endswith(r"(?=\S)"):  # '12.' also starts lines inside an entry, so keep only 1, 2, 3, ...
            kept, want = [], 1
            for m in marks:
                if int(m[1][:-1]) == want:
                    kept.append(m)
                    want += 1
            marks = kept
        # Labels further down belong to something else, such as a numbered list in the appendix.
        if len(marks) >= 2 and marks[0].start() < 300:
            ends = [m.start() for m in marks[1:]] + [len(tail)]
            return [(m[1].strip("[]."), tail[m.end() : end]) for m, end in zip(marks, ends, strict=True)]
    return []


_ENTRY_END = re.compile(r"(?:[.)\]]|https?://\S+|doi\S*\s?\S+|\d)\s*$")


def _ends_entry(lines: list[str], i: int) -> bool:
    link = re.search(r"https?://\S+\s*$|\bdoi\S*\s*$", lines[i - 1]) if i else None  # it may go on in the next line
    return bool(_ENTRY_END.search(lines[i]) or (link and " " not in lines[i].strip()))


def _unlabelled(tail: str, headed: bool = True) -> list[tuple[str, str]]:
    """Entries that start with names: APA and the like, where the year follows the names or ends the entry."""
    lines = [x for x in tail.split("\n") if x.strip() and not re.fullmatch(r"\s*\d{1,4}\s*", x)]
    starts: list[int] = []
    for year in (_YEAR_IN_PARENTHESES, _YEAR_ALONE):
        found, last, unnamed = [], -1, []
        for i, line in enumerate(lines):
            here = f" {line.strip()} "
            for m in year.finditer(here + (lines[i + 1].strip() if i + 1 < len(lines) else "") + " "):
                if m.start() >= len(here):
                    break
                # Longest run of lines that is nothing but names, behind the previous entry. Long author lists span many.
                best = None
                for j in range(i, max(last, i - 25), -1):
                    if _only_names(" ".join([*lines[j:i], here[: m.start()]])) and (j == 0 or _ends_entry(lines, j - 1)):
                        best = j
                if best is None and m[0].rstrip().endswith("."):  # a web page may stand there without an author
                    near = [j for j in range(i, max(last, i - 4), -1) if j and lines[j][:1].isupper() and _ends_entry(lines, j - 1)]
                    unnamed += near[:1]
                if best is not None:
                    found.append(best)
                    last = i
                    break
        if len(found) >= 5 * len(unnamed):
            found = sorted({*found, *unnamed})
        if len(found) > len(starts):
            starts = found
    if not headed and len(starts) < 5:
        return []
    if len(starts) < 3:
        # 'Names. Title. Venue, 2010.' An entry ends with its year or a link, and the next one starts with names.
        starts = [0] if lines else []
        for i in range(1, len(lines)):
            ended = re.search(r"(?:\b(?:1[89]|20)\d\d[a-z]?\.|https?://\S+|\bURL\s\S+)\s*$", lines[i - 1])
            if ended and re.match(r"[^\W\d_][\w'’.-]*,?\s+[^\W\d_]", lines[i]) and lines[i][0].isupper():
                starts.append(i)
        if len(starts) < 3:
            return []
    ends = [*starts[1:], len(lines)]
    out = [(str(n), "\n".join(lines[a:b])) for n, (a, b) in enumerate(zip(starts, ends, strict=True), 1)]
    return out


def split_reference_text(s: str) -> list[Entry]:
    """References from plain text, after a 'References' heading. An appendix can have a list of its own."""
    best: list[tuple[str, str]] = []
    headings = list(_LIST_HEADING.finditer(s))
    starts = [h.end() for h in headings]
    if not starts:  # some journals print no heading, then the last list that starts with [1] or 1. counts
        starts = [m.start() for m in re.finditer(r"(?m)^[ \t]*(?:\[1\]|1\.)\s", s)][-1:]
    for n, start in enumerate(starts):
        tail = s[start : headings[n + 1].start() if n + 1 < len(headings) else len(s)]
        found = _labelled(tail) or _unlabelled(tail)
        if len(found) > len(best):
            best = found
    if not best:
        best = _unlabelled(s[len(s) * 3 // 5 :], headed=False)
    out = []
    for key, raw in best:
        raw = re.split(r"\n\s*(?=(?:Appendix|Appendices|Supplementa\w+|Acknowledge?ments?|Tables?|Figures?)\b)", raw)[0]
        raw = re.sub(r"(?<=[a-z])-\s*\n\s*(?=[a-z])", "", re.sub(r"\ufffe\n?", "-\n", raw))
        raw = re.sub(r"(https?://\S*[/.\-_=])\s*\n\s*(?=\S)", r"\1", raw)  # links broken at the line end
        raw = re.sub(r"\s+", " ", raw).strip()
        # Behind the last entry the paper may go on. Only a very long list of authors makes an entry this long.
        out.append(parse_entry(key, raw[:3000] if key != best[-1][0] else raw[:700]))
    return out
