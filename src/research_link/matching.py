"""Deciding which paper a reference means. Clear cases are matched, everything else is left for a person."""

from __future__ import annotations

import difflib
import hashlib
import json
import re
import sqlite3
from dataclasses import dataclass, field

from . import text
from .bib import Entry
from .sources import Meta

SIMILAR = 0.85
MAX_YEARS_APART = 5  # a conference and a journal version of the same work


@dataclass
class Result:
    status: str  # matched, new, unresolved, ignored
    reason: str
    paper_id: int | None = None
    candidates: list[int] = field(default_factory=list)
    decision_id: int | None = None
    meta: Meta | None = None


def fingerprint(e: Entry) -> str:
    """The same for the same entry in another paper, whatever its citation key."""
    what = text.norm(e.title) if e.title and e.title_sure else text.norm(text.plain(e.raw))
    first = text.surname(e.authors[0]) if e.authors and e.title_sure else ""
    return hashlib.sha256(json.dumps([what, first, e.year, sorted(e.ids.items())]).encode()).hexdigest()[:32]


def similarity(a: str, b: str) -> float:
    a, b = text.norm(a), text.norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    ratio = difflib.SequenceMatcher(None, a, b, autojunk=False).ratio()
    # 'Title II' is close to 'Title' letter by letter, but another paper.
    numbers = [set(re.findall(r"\b(?:\d+|i{1,3}|iv|v|vi{1,3}|ix|x)\b", t)) for t in (a, b)]
    return ratio if numbers[0] == numbers[1] else min(ratio, SIMILAR)


def same_topic(a: str, b: str) -> bool:
    """Loose check that an identifier belongs to the title next to it. Titles change between versions."""
    if similarity(a, b) >= 0.6:
        return True
    x, y = set(text.norm(a).split()), set(text.norm(b).split())
    return len(x & y) >= max(2, 0.6 * min(len(x), len(y)))


def _surnames(db: sqlite3.Connection, paper_id: int) -> list[str]:
    return [r[0] for r in db.execute("SELECT surname FROM authors WHERE paper_id = ? ORDER BY pos", (paper_id,)) if r[0]]


def authors_agree(known: list[str], e: Entry) -> bool | None:
    """None if there is nothing to compare."""
    theirs = [s for s in map(text.surname, e.authors) if s]
    if not known or not (theirs or e.raw):
        return None
    words = set(theirs) if e.title_sure and theirs else set(text.norm(text.plain(e.raw)).split())
    if known[0] in words:
        shared = sum(k in words for k in known)
        return shared >= len(known) / 2 or bool(re.search(r"(?i)et\s*al|others", e.raw))
    return sum(k in words for k in known) >= max(2, 0.8 * len(known))


def _other_people(known: list[str], e: Entry) -> bool:
    """Both sides name their authors and share none, not even somewhere in the entry."""
    words = set(text.norm(text.plain(e.raw)).split()) | {text.surname(a) for a in e.authors}
    return bool(known and e.authors) and not words & set(known)


def _contains_title(raw: str, title: str) -> bool:
    """The full title stands in the entry between punctuation, so 'X' is not found in 'X II' or 'On X'."""
    words = re.findall(r"\w+", text.fold(title))
    pattern = r"(?:^|[.,:;“\"(\]]\s*)" + r"\W+".join(map(re.escape, words)) + r"\s*(?:[.,;”\"?!()]|$)"
    return bool(re.search(pattern, text.fold(text.plain(raw))))


def _distinctive(title: str) -> bool:
    words = text.norm(title).split()
    return len(words) >= 3 and sum(map(len, words)) >= 14


def _by_title(db: sqlite3.Connection, e: Entry) -> tuple[list[int], list[int]]:
    """Papers with the same title, and papers with a similar one."""
    title = text.norm(e.title or "")
    raw = text.norm(text.plain(e.raw))
    same, similar = [], []
    for r in db.execute("SELECT id, title, norm_title, year FROM papers WHERE merged_into IS NULL AND norm_title <> ''"):
        if e.title and e.title_sure:
            if r["norm_title"] == title:
                same.append(r["id"])
            elif abs(len(r["norm_title"]) - len(title)) < 0.35 * len(title) and similarity(title, r["norm_title"]) >= SIMILAR:
                similar.append(r["id"])
        elif r["norm_title"] in raw:
            # A short title such as 'Graph Theory' needs all authors and the year to be sure.
            known = _surnames(db, r["id"])
            exact = r["year"] and r["year"] == e.year and known and set(known) <= set(raw.split())
            sure = _contains_title(e.raw, r["title"]) and (_distinctive(r["title"]) or exact)
            (same if sure else similar).append(r["id"])
    if not (e.title and e.title_sure):
        similar = [p for p in similar if authors_agree(_surnames(db, p), e)]
    return same, similar


def match(db: sqlite3.Connection, e: Entry, known: dict[tuple[str, str], Meta], decisions: bool = True) -> Result:
    if decisions:
        d = db.execute(
            "SELECT id, action, paper_id FROM decisions WHERE fingerprint = ? AND undone_at IS NULL ORDER BY id DESC LIMIT 1",
            (fingerprint(e),),
        ).fetchone()
        if d and d["action"] == "ignore":
            return Result("ignored", "decided before", decision_id=d["id"])
        if d and d["paper_id"]:
            return Result("matched", "decided before", resolve_merge(db, d["paper_id"]), decision_id=d["id"])

    by_id: dict[int, str] = {}
    for kind, value in e.ids.items():
        r = db.execute("SELECT paper_id FROM identifiers WHERE kind = ? AND value = ?", (kind, value)).fetchone()
        if r:
            by_id[r[0]] = kind
    if len(by_id) > 1:
        return Result("unresolved", "its DOI and its arXiv ID belong to different papers", candidates=list(by_id))
    if by_id:
        [(paper_id, kind)] = by_id.items()
        title = db.execute("SELECT title FROM papers WHERE id = ?", (paper_id,)).fetchone()[0]
        if e.title and e.title_sure and not same_topic(e.title, title):
            return Result("unresolved", f"its {kind} ID belongs to a paper with another title", candidates=[paper_id])
        return Result("matched", f"same {kind} ID", paper_id)

    same, similar = _by_title(db, e)
    if e.title_sure:  # 'Graph Theory' by other people is another book, not a conflict
        same, similar = ([p for p in ps if not _other_people(_surnames(db, p), e)] for ps in (same, similar))
    clear, doubts = [], []
    for paper_id in same:
        year = db.execute("SELECT year FROM papers WHERE id = ?", (paper_id,)).fetchone()[0]
        agree = authors_agree(_surnames(db, paper_id), e)
        other = [r["value"] for kind in e.ids for r in db.execute("SELECT value FROM identifiers WHERE paper_id = ? AND kind = ?", (paper_id, kind))]
        if agree is None:
            doubts.append("the authors cannot be compared")
        elif not agree:
            doubts.append("the authors differ")
        elif other:
            doubts.append(f"the identifiers differ ({other[0]})")
        elif year and e.year and abs(year - e.year) > MAX_YEARS_APART:
            doubts.append(f"the years are far apart ({year} and {e.year})")
        else:
            clear.append((paper_id, "same title and authors" + (f", years {year}/{e.year}" if year and e.year and year != e.year else "")))
    if len(clear) == 1 and not doubts:
        return Result("matched", clear[0][1], clear[0][0])
    if same:
        why = "several papers have this title" if len(same) > 1 else f"same title, but {doubts[0]}"
        return Result("unresolved", why, candidates=same + similar)
    if similar:
        return Result("unresolved", "only a similar title is in the library", candidates=similar)

    meta = next((known[k] for k in e.ids.items() if k in known), None)
    if meta:
        if e.title and e.title_sure and not same_topic(e.title, meta.title):
            return Result("unresolved", f"its ID belongs to another paper: “{meta.title}”")
        # The reference spelled the title differently than the paper itself, which may be here already.
        r = db.execute("SELECT id FROM papers WHERE norm_title = ? AND merged_into IS NULL", (text.norm(meta.title),)).fetchall()
        if r:
            return Result("unresolved", "its ID belongs to a paper that may already be here", candidates=[x[0] for x in r])
        return Result("new", "new, looked up by its ID", meta=meta)
    if e.title and e.title_sure:
        return Result("new", "new, as described in the reference")
    return Result("unresolved", "the title could not be recognised" + (", so its ID is unchecked" if e.ids else ""))


def resolve_merge(db: sqlite3.Connection, paper_id: int) -> int:
    while r := db.execute("SELECT merged_into FROM papers WHERE id = ? AND merged_into IS NOT NULL", (paper_id,)).fetchone():
        paper_id = r[0]
    return paper_id
