"""The library: adding papers, resolving references, searching, and walking the citation graph."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import threading
from collections import deque
from datetime import datetime, timedelta
from pathlib import Path

from . import citing, latex, pdf, text
from .bib import Entry
from .db import Database
from .matching import (
    MAX_YEARS_APART,
    Result,
    authors_agree,
    fingerprint,
    match,
    resolve_merge,
    similarity,
)
from .sources import Meta, SourceError, Sources

CHUNK = 1500
MAX_LOOKUPS = 10  # papers per call whose published version is searched, about a second each
_BIBTEX_TYPES = {
    "article-journal": ("article", "journal"),
    "paper-conference": ("inproceedings", "booktitle"),
    "chapter": ("incollection", "booktitle"),
    "book": ("book", "series"),
    "thesis": ("phdthesis", "school"),
    "report": ("techreport", "institution"),
}


class LibraryError(Exception):
    """Something the caller can fix. The message says how."""


class Library:
    def __init__(self, state_dir: Path, library_dir: Path, sources: Sources | None = None, lookups: bool = True):
        state_dir.mkdir(parents=True, exist_ok=True)
        self.dir = library_dir
        for name in ("inbox", "papers", "backups"):
            (library_dir / name).mkdir(parents=True, exist_ok=True)
        self.db = Database(state_dir / "library.sqlite3")
        self.sources = sources or Sources(state_dir, lookups)

    # --- adding ------------------------------------------------------------------------------------------------

    def add(self, identifier: str) -> dict:
        ids = text.identifiers(identifier)
        if "arxiv" in ids:
            found = text.find_arxiv(identifier)
            return self.add_arxiv(ids["arxiv"], found[1] if found else None)
        if "doi" in ids:
            return self.add_doi(ids["doi"])
        raise LibraryError(f"“{identifier}” is neither an arXiv ID nor a DOI. For a file use add_pdf.")

    def add_arxiv(self, arxiv_id: str, version: str | None = None) -> dict:
        with self.db.read() as db:
            r = db.execute(
                "SELECT d.id, d.paper_id, d.source FROM identifiers i JOIN documents d USING (paper_id)"
                " WHERE i.kind = 'arxiv' AND i.value = ? AND d.source LIKE 'arxiv:%' ORDER BY d.id DESC",
                (arxiv_id,),
            ).fetchall()
        if have := next((x for x in r if version and x["source"] == f"arxiv:{arxiv_id}{version}"), None):
            return self._already(have["paper_id"])
        meta = self.sources.arxiv_many([arxiv_id]).get(arxiv_id)
        if not meta:
            raise LibraryError(f"arXiv has no paper {arxiv_id}")
        version = version or meta.version or "v1"
        source = f"arxiv:{arxiv_id}{version}"
        if have := next((x for x in r if x["source"] == source), None):
            return self._already(have["paper_id"])
        kind, extra = "latex", []
        try:
            data = self.sources.arxiv_source(arxiv_id, version)
            if data[:5] == b"%PDF-":
                kind, doc = "pdf", pdf.parse(data)
            else:
                doc = latex.parse(latex.unpack(data))
        except (SourceError, ValueError) as e:
            extra = [f"LaTeX source not usable ({e}), read from the PDF instead"]
            data = self.sources.arxiv_pdf(arxiv_id, version)
            kind, doc = "pdf", pdf.parse(data)
        doc.warnings += extra
        suffix = ".pdf" if kind == "pdf" else ".gz" if data[:2] == b"\x1f\x8b" else ".src"
        file = self._keep(f"arxiv-{arxiv_id.replace('/', '-')}{version}{suffix}", data)
        return self._store(meta, doc, kind, source, file)

    def add_doi(self, doi: str) -> dict:
        """The publisher's text is usually not free, so look for the same paper on arXiv."""
        if not self.sources.lookups:
            raise LibraryError("Outside lookups are switched off, so a DOI cannot be looked up. Add the PDF with add_pdf.")
        meta = self.sources.crossref_many([doi]).get(doi)
        if not meta:
            raise LibraryError(f"Crossref has no paper with the DOI {doi}")
        with self.db.write() as db:
            paper_id, duplicates = self._paper_for(db, meta)
            has_text = db.execute("SELECT 1 FROM documents WHERE paper_id = ?", (paper_id,)).fetchone()
        if has_text:
            return self._already(paper_id)
        on_arxiv = self._find_on_arxiv(meta.title, meta.authors, meta.year)
        if on_arxiv:
            self._attach_arxiv(paper_id, on_arxiv)
            return self.add_arxiv(on_arxiv.ids["arxiv"])
        rematched = self.rematch()
        return self._summary(paper_id) | {
            "text": "none: not found on arXiv. Put the PDF into the inbox and call add_pdf with this paper_id.",
            "possible_duplicates": duplicates,
            "references_resolved_by_this": rematched,
        }

    def add_pdf(
        self,
        filename: str,
        title: str | None = None,
        authors: list[str] | None = None,
        year: int | None = None,
        identifier: str | None = None,
        paper_id: int | None = None,
    ) -> dict:
        inbox = (self.dir / "inbox").resolve()
        path = (inbox / filename).resolve()
        if not path.is_relative_to(inbox) or not path.is_file():
            files = sorted(str(p.relative_to(inbox)) for p in inbox.rglob("*.pdf"))[:50]
            raise LibraryError(f"no file “{filename}” in the inbox. PDFs there: {', '.join(files) or 'none'}")
        data = path.read_bytes()
        if data[:1024].find(b"%PDF-") < 0:
            raise LibraryError(f"“{filename}” is not a PDF")
        digest = hashlib.sha256(data).hexdigest()
        with self.db.read() as db:
            have = db.execute("SELECT paper_id FROM documents WHERE source = ?", (f"pdf:{digest}",)).fetchone()
        if have:
            return self._already(have[0])
        try:
            doc = pdf.parse(data)
        except ValueError as e:
            raise LibraryError(str(e)) from e
        meta = self._pdf_meta(doc, title, authors, year, identifier, paper_id)
        stem = re.sub(r"[^\w.-]+", "-", path.stem)[:80]
        return self._store(meta, doc, "pdf", f"pdf:{digest}", self._keep(f"{stem}-{digest[:8]}.pdf", data), paper_id)

    def reread(self, paper_id: int) -> dict:
        """Read the kept files again, after the program learned to read them better. Decisions are kept."""
        with self.db.read() as db:
            pid = self._require(db, paper_id)["id"]
            documents = db.execute("SELECT * FROM documents WHERE paper_id = ? ORDER BY id", (pid,)).fetchall()
        if not documents:
            raise LibraryError("this paper has no text yet, so there is nothing to read again")
        before = self._summary(pid)["references"]
        read = []
        for d in documents:
            try:
                data = (self.dir / d["file"]).read_bytes()
                doc = pdf.parse(data) if data[:1024].find(b"%PDF-") >= 0 else latex.parse(latex.unpack(data))
            except (OSError, ValueError) as e:
                raise LibraryError(f"its file {d['file']} cannot be read again, nothing was changed: {e}") from e
            read.append((d, doc))
        for d, doc in read:
            self._store(None, doc, d["kind"], d["source"], d["file"], pid, replaces=d["id"])
        return self._summary(pid) | {"references_before": before}

    def _pdf_meta(self, doc, title, authors, year, identifier, paper_id) -> Meta | None:
        if paper_id is not None:
            with self.db.read() as db:
                self._require(db, paper_id)
            return None
        ids = text.identifiers(identifier or "")
        if identifier and not ids:
            raise LibraryError(f"“{identifier}” is neither an arXiv ID nor a DOI")
        front = doc.sections[0].body if doc.sections else ""
        given = bool(ids)
        if not ids and not title:
            # The stamp that arXiv prints on page one names this very paper.
            stamp = re.search(r"arXiv:\S+\s+\[[\w.-]+\]\s+\d{1,2} \w{3} \d{4}", front)
            ids, given = text.identifiers(stamp[0] if stamp else front), bool(stamp)
        found = None
        if ids:
            try:
                if "arxiv" in ids:
                    found = self.sources.arxiv_many([ids["arxiv"]]).get(ids["arxiv"])
                if not found and "doi" in ids:
                    found = self.sources.crossref_many([ids["doi"]]).get(ids["doi"])
            except SourceError as e:
                doc.warnings.append(str(e))
        # An ID on the first page may belong to a cited paper. It counts only if its title is there too.
        if found and (given or text.norm(found.title) in text.norm(front)):
            return found
        if not title and (found := self._recognise(front, doc.warnings)):
            return found
        if not title:
            hint = f" The file itself says “{doc.title}”." if doc.title else ""
            raise LibraryError(f"cannot tell which paper this is. Pass the title and authors.{hint} First page: {front[:600]}")
        return Meta(title=title, authors=authors or [], year=year, ids=ids if given else {})

    def _recognise(self, front: str, warnings: list[str]) -> Meta | None:
        """The paper whose title and first author stand on the first page, according to Crossref."""
        page = text.norm(front)
        try:
            for m in self.sources.crossref_suggest(" ".join(front.split())[:300], 5):
                title = text.norm(m.title)
                if len(title.split()) >= 4 and title in page[:1500] and m.authors and text.surname(m.authors[0]) in page[:3000].split():
                    return m
        except SourceError as e:
            warnings.append(str(e))
        return None

    def _keep(self, name: str, data: bytes) -> str:
        target = self.dir / "papers" / name
        partial = target.with_name(target.name + ".part")
        partial.write_bytes(data)
        partial.replace(target)
        return f"papers/{name}"

    def _store(
        self, meta: Meta | None, doc: latex.Document, kind: str, source: str, file: str, paper_id: int | None = None, replaces: int | None = None
    ) -> dict:
        known = self._look_up(doc.entries, doc.warnings)
        with self.db.write() as db:
            duplicates: list[dict] = []
            if paper_id is None:
                paper_id, duplicates = self._paper_for(db, meta)
            old: dict[str, sqlite3.Row] = {}
            if replaces is not None:
                # The same entries keep their ID, and what was decided about them, even if they are understood differently now.
                old = {_squash(r["raw"]): r for r in db.execute("SELECT * FROM refs WHERE document_id = ?", (replaces,))}
                db.execute("DELETE FROM search WHERE section_id IN (SELECT id FROM sections WHERE document_id = ?)", (replaces,))
                db.execute("DELETE FROM documents WHERE id = ?", (replaces,))
            try:
                document_id = db.execute(
                    "INSERT INTO documents (id, paper_id, kind, source, file, macros, warnings) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (replaces, paper_id, kind, source, file, json.dumps(doc.macros), json.dumps(doc.warnings)),
                ).lastrowid
            except sqlite3.IntegrityError as e:
                raise LibraryError("this version was just added by another session") from e
            section_ids = [self._insert_section(db, paper_id, document_id, n, s) for n, s in enumerate(doc.sections)]
            by_key: dict[str, int] = {}
            for n, e in enumerate(doc.entries):
                before = old.pop(_squash(e.raw), None)
                if before and before["decision_id"]:
                    db.execute("UPDATE decisions SET fingerprint = ? WHERE id = ?", (fingerprint(e), before["decision_id"]))
                ref_id = db.execute(
                    "INSERT INTO refs (id, document_id, pos, key, raw, title, title_sure, authors, year, venue, ids, fingerprint,"
                    " status, reason) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'unresolved', '')",
                    (before["id"] if before else None, document_id, n, e.key, e.raw, e.title, e.title_sure, json.dumps(e.authors),
                     e.year, e.venue, json.dumps(e.ids), fingerprint(e)),
                ).lastrowid  # fmt: skip
                by_key.setdefault(e.key, ref_id)
                self._apply(db, ref_id, e, match(db, e, known))
            db.executemany(
                "INSERT INTO citations VALUES (?, ?, ?)",
                [(by_key[c.key], section_ids[c.section], c.context) for c in doc.citations if c.key in by_key],
            )
        rematched = self.rematch()
        return self._summary(paper_id) | {
            "read_from": kind,
            "warnings": doc.warnings,
            "possible_duplicates": duplicates,
            "references_resolved_by_this": rematched,
        }

    def _look_up(self, entries: list[Entry], warnings: list[str]) -> dict[tuple[str, str], Meta]:
        """Titles behind the IDs of references that are not in the library yet. Shows wrong IDs too."""
        with self.db.read() as db:
            have = {(r[0], r[1]) for r in db.execute("SELECT kind, value FROM identifiers")}
        wanted = {(k, v) for e in entries for k, v in e.ids.items()} - have
        found: dict[tuple[str, str], Meta] = {}
        for kind, fetch in (("arxiv", self.sources.arxiv_many), ("doi", self.sources.crossref_many)):
            values = sorted(v for k, v in wanted if k == kind)
            if values:
                try:
                    found |= {(kind, v): m for v, m in fetch(values).items()}
                except SourceError as e:
                    warnings.append(f"IDs of references were not checked: {e}")
        return found

    def _insert_section(self, db: sqlite3.Connection, paper_id: int, document_id: int, pos: int, s: latex.Section) -> int:
        section_id = db.execute(
            "INSERT INTO sections (document_id, pos, level, number, title, body) VALUES (?, ?, ?, ?, ?, ?)",
            (document_id, pos, s.level, s.number, s.title, s.body),
        ).lastrowid
        for start, chunk in _chunks(s.body):
            db.execute(
                "INSERT INTO search (title, body, kind, paper_id, section_id, start) VALUES (?, ?, 'text', ?, ?, ?)",
                (s.title, text.plain(chunk), paper_id, section_id, start),
            )
        return section_id

    # --- papers ------------------------------------------------------------------------------------------------

    def _paper_for(self, db: sqlite3.Connection, meta: Meta) -> tuple[int, list[dict]]:
        """The paper that this metadata describes, new if needed, and papers it might duplicate."""
        e = Entry("", f"{', '.join(meta.authors)}. {meta.title}.", meta.title, True, meta.authors, meta.year, meta.ids)
        r = match(db, e, {}, decisions=False)
        owners = {k: self._owner(db, k, v) for k, v in meta.ids.items()}
        paper_id = next((p for p in owners.values() if p), None) or (r.paper_id if r.status == "matched" else None)
        others = [c for c in r.candidates if c != paper_id]
        if paper_id is None:
            paper_id = self._new_paper(db, meta, verified=True)
        else:
            self._describe(db, paper_id, meta)
        return paper_id, [self._brief(db, p) for p in others]

    @staticmethod
    def _owner(db: sqlite3.Connection, kind: str, value: str) -> int | None:
        r = db.execute("SELECT paper_id FROM identifiers WHERE kind = ? AND value = ?", (kind, value)).fetchone()
        return r[0] if r else None

    def _new_paper(self, db: sqlite3.Connection, meta: Meta, verified: bool) -> int:
        paper_id = db.execute("INSERT INTO papers (title, norm_title, verified) VALUES (?, ?, 0)", (meta.title, text.norm(meta.title))).lastrowid
        self._describe(db, paper_id, meta, verified)
        return paper_id

    def _describe(self, db: sqlite3.Connection, paper_id: int, meta: Meta, verified: bool = True) -> None:
        """Set metadata. What is verified already is only completed, not replaced."""
        old = db.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if old["verified"]:
            db.execute(
                "UPDATE papers SET year = coalesce(year, ?), venue = coalesce(venue, ?), abstract = coalesce(abstract, ?) WHERE id = ?",
                (meta.year, meta.venue, meta.abstract, paper_id),
            )
        else:
            db.execute(
                "UPDATE papers SET title = ?, norm_title = ?, year = ?, venue = ?, abstract = ?, verified = ? WHERE id = ?",
                (meta.title, text.norm(meta.title), meta.year, meta.venue, meta.abstract, verified, paper_id),
            )
        if not old["verified"] or not db.execute("SELECT 1 FROM authors WHERE paper_id = ?", (paper_id,)).fetchone():
            db.execute("DELETE FROM authors WHERE paper_id = ?", (paper_id,))
            db.executemany(
                "INSERT INTO authors VALUES (?, ?, ?, ?)",
                [(paper_id, n, a, text.surname(a)) for n, a in enumerate(meta.authors)],
            )
        for kind, value in meta.ids.items():
            db.execute("INSERT OR IGNORE INTO identifiers VALUES (?, ?, ?)", (kind, value, paper_id))
        if meta.csl:
            db.execute("UPDATE papers SET csl = ? WHERE id = ?", (json.dumps(meta.csl), paper_id))
        self._index_paper(db, paper_id)

    def _index_paper(self, db: sqlite3.Connection, paper_id: int) -> None:
        db.execute("DELETE FROM search WHERE kind = 'paper' AND paper_id = ?", (paper_id,))
        p = db.execute("SELECT title, abstract FROM papers WHERE id = ? AND merged_into IS NULL", (paper_id,)).fetchone()
        if p:
            body = "; ".join(self._authors(db, paper_id)) + ". " + text.plain(p["abstract"] or "")
            db.execute("INSERT INTO search (title, body, kind, paper_id) VALUES (?, ?, 'paper', ?)", (p["title"], body, paper_id))

    @staticmethod
    def _authors(db: sqlite3.Connection, paper_id: int) -> list[str]:
        return [r[0] for r in db.execute("SELECT name FROM authors WHERE paper_id = ? ORDER BY pos", (paper_id,))]

    def _require(self, db: sqlite3.Connection, paper_id: int) -> sqlite3.Row:
        r = db.execute("SELECT * FROM papers WHERE id = ?", (resolve_merge(db, paper_id),)).fetchone()
        if not r:
            raise LibraryError(f"there is no paper {paper_id}")
        return r

    def _brief(self, db: sqlite3.Connection, paper_id: int) -> dict:
        p = self._require(db, paper_id)
        authors = self._authors(db, p["id"])
        return {
            "paper_id": p["id"],
            "title": p["title"],
            "authors": authors if len(authors) <= 4 else [*authors[:3], f"and {len(authors) - 3} more"],
            "year": p["year"],
            "ids": {r["kind"]: r["value"] for r in db.execute("SELECT * FROM identifiers WHERE paper_id = ? ORDER BY value DESC", (p["id"],))},
            "has_text": bool(db.execute("SELECT 1 FROM documents WHERE paper_id = ?", (p["id"],)).fetchone()),
        }

    def _summary(self, paper_id: int) -> dict:
        with self.db.read() as db:
            counts = dict(
                db.execute(
                    "SELECT status, count(*) FROM refs JOIN documents d ON d.id = document_id WHERE d.paper_id = ? GROUP BY status",
                    (resolve_merge(db, paper_id),),
                ).fetchall()
            )
            return self._brief(db, paper_id) | {"references": counts}

    def _already(self, paper_id: int) -> dict:
        return {"already_in_library": True} | self._summary(paper_id)

    def paper(self, paper_id: int) -> dict:
        with self.db.read() as db:
            p = self._require(db, paper_id)
            pid = p["id"]
            documents = []
            for d in db.execute("SELECT * FROM documents WHERE paper_id = ? ORDER BY id DESC", (pid,)):
                rows = db.execute("SELECT pos, level, number, title, length(body) AS n FROM sections WHERE document_id = ? ORDER BY pos", (d["id"],))
                documents.append(
                    {
                        "document_id": d["id"], "read_from": d["kind"], "source": d["source"], "file": d["file"],
                        "warnings": json.loads(d["warnings"]),
                        "sections": [{"section": s["pos"], "heading": f"{s['number']} {s['title']}".strip(), "characters": s["n"]} for s in rows],
                    }
                )  # fmt: skip
            return self._brief(db, pid) | {
                "authors": self._authors(db, pid),
                "venue": p["venue"],
                "abstract": p["abstract"],
                "metadata_verified": bool(p["verified"]),
                "tags": [r[0] for r in db.execute("SELECT tag FROM tags WHERE paper_id = ? ORDER BY tag", (pid,))],
                "notes": [dict(r) for r in db.execute("SELECT id AS note_id, body, created_at FROM notes WHERE paper_id = ?", (pid,))],
                "documents": documents,
                "references": self._summary(pid)["references"],
                "cited_by_in_library": len(self._citing(db, pid)),
            }

    def papers(self, tag: str | None, only_with_text: bool, limit: int, offset: int) -> dict:
        where = "merged_into IS NULL"
        args: list[object] = []
        if tag:
            where += " AND id IN (SELECT paper_id FROM tags WHERE tag = ?)"
            args.append(_tag(tag))
        if only_with_text:
            where += " AND id IN (SELECT paper_id FROM documents)"
        with self.db.read() as db:
            total = db.execute(f"SELECT count(*) FROM papers WHERE {where}", args).fetchone()[0]
            rows = db.execute(f"SELECT id FROM papers WHERE {where} ORDER BY id DESC LIMIT ? OFFSET ?", (*args, limit, offset)).fetchall()
            return {"total": total, "papers": [self._brief(db, r[0]) for r in rows]}

    def section(self, paper_id: int, section: str, start: int, max_characters: int, document_id: int | None) -> dict:
        with self.db.read() as db:
            pid = self._require(db, paper_id)["id"]
            d = db.execute(
                "SELECT * FROM documents WHERE paper_id = ? AND id = coalesce(?, id) ORDER BY kind = 'latex' DESC, id DESC", (pid, document_id)
            ).fetchone()
            if not d:
                raise LibraryError(f"paper {paper_id} has no text" + (f" with document_id {document_id}" if document_id else " yet, only metadata"))
            rows = db.execute("SELECT * FROM sections WHERE document_id = ? ORDER BY pos", (d["id"],)).fetchall()
        wanted = section.strip().lower()
        hit = next((r for r in rows if wanted.startswith("#") and str(r["pos"]) == wanted[1:]), None)
        hit = hit or next((r for r in rows if r["number"] and r["number"].lower() == wanted), None)
        hit = hit or next((r for r in rows if r["title"].lower() == wanted), None)
        hit = hit or next((r for r in rows if len(wanted) > 2 and wanted in r["title"].lower()), None)
        if not hit:
            some = ", ".join(f"{r['number']} {r['title']}".strip() for r in rows[:60])
            raise LibraryError(f"no section “{section}”. Sections: {some}")
        body = hit["body"][start : start + max_characters]
        end = start + len(body)
        return {
            "paper_id": pid,
            "document_id": d["id"],
            "read_from": d["kind"],
            "source": d["source"],
            "section": f"#{hit['pos']}",
            "heading": f"{hit['number']} {hit['title']}".strip(),
            "start": start,
            "text": body,
            "next_start": end if end < len(hit["body"]) else None,
            "macros": _used_macros(body, json.loads(d["macros"])),
        }

    def remove(self, paper_id: int) -> dict:
        with self.db.write() as db:
            pid = self._require(db, paper_id)["id"]
            brief = self._brief(db, pid)
            files = [r[0] for r in db.execute("SELECT file FROM documents WHERE paper_id = ?", (pid,))]
            db.execute("DELETE FROM search WHERE kind = 'text' AND paper_id = ?", (pid,))
            db.execute("DELETE FROM documents WHERE paper_id = ?", (pid,))
            cited = bool(db.execute("SELECT 1 FROM refs WHERE paper_id = ?", (pid,)).fetchone())
            if not cited:
                db.execute("DELETE FROM search WHERE paper_id = ?", (pid,))
                db.execute("DELETE FROM papers WHERE merged_into = ?", (pid,))
                db.execute("DELETE FROM papers WHERE id = ?", (pid,))
        return {
            "removed": brief["title"],
            "still_known_as_reference": cited,
            "files_left_on_disk": files,
        }

    # --- references --------------------------------------------------------------------------------------------

    def _apply(self, db: sqlite3.Connection, ref_id: int, e: Entry, r: Result) -> None:
        if r.status == "new":
            meta = r.meta or Meta(e.title or "", e.authors, e.year, e.venue, ids=e.ids)
            r.paper_id, r.status = self._new_paper(db, meta, verified=r.meta is not None), "matched"
        elif r.status == "matched":
            # Another ID of the same paper is worth keeping, unless a paper has it already.
            kinds = {x[0] for x in db.execute("SELECT kind FROM identifiers WHERE paper_id = ?", (r.paper_id,))}
            for kind, value in e.ids.items():
                if kind not in kinds and e.title_sure:
                    db.execute("INSERT OR IGNORE INTO identifiers VALUES (?, ?, ?)", (kind, value, r.paper_id))
        db.execute(
            "UPDATE refs SET status = ?, paper_id = ?, reason = ?, decision_id = ? WHERE id = ?",
            (r.status, r.paper_id, r.reason, r.decision_id, ref_id),
        )

    @staticmethod
    def _entry(r: sqlite3.Row) -> Entry:
        return Entry(r["key"], r["raw"], r["title"], bool(r["title_sure"]), json.loads(r["authors"]), r["year"], json.loads(r["ids"]), r["venue"])

    def rematch(self) -> int:
        """A new paper can make earlier unclear references clear. Undone decisions stay open."""
        done = 0
        with self.db.write() as db:
            for r in db.execute("SELECT * FROM refs WHERE status = 'unresolved' AND decision_id IS NULL").fetchall():
                e = self._entry(r)
                result = match(db, e, {})
                if result.status == "matched":
                    self._apply(db, r["id"], e, result)
                    done += 1
                elif result.status == "unresolved" and result.reason != r["reason"] and result.candidates:
                    db.execute("UPDATE refs SET reason = ? WHERE id = ?", (result.reason, r["id"]))
        return done

    def unresolved(self, paper_id: int | None, limit: int, offset: int, suggest: bool) -> dict:
        where, args = "r.status = 'unresolved'", []
        with self.db.read() as db:
            if paper_id is not None:
                where += " AND d.paper_id = ?"
                args.append(self._require(db, paper_id)["id"])
            base = f"FROM refs r JOIN documents d ON d.id = r.document_id WHERE {where}"
            # The same entry in several papers is one question.
            total = db.execute(f"SELECT count(DISTINCT r.fingerprint) {base}", args).fetchone()[0]
            rows = db.execute(
                f"SELECT r.*, d.paper_id AS citing, count(*) AS times {base} GROUP BY r.fingerprint ORDER BY times DESC, min(r.id) LIMIT ? OFFSET ?",
                (*args, limit, offset),
            ).fetchall()
            out = []
            for r in rows:
                candidates = match(db, self._entry(r), {}, decisions=False).candidates
                contexts = db.execute("SELECT context FROM citations WHERE ref_id = ? LIMIT 2", (r["id"],))
                out.append(
                    {
                        "ref_id": r["id"],
                        "in_paper": self._brief(db, r["citing"])["title"],
                        "same_entry_in_papers": r["times"],
                        "entry": r["raw"],
                        "why_unclear": r["reason"],
                        "guessed_title": r["title"],
                        "year": r["year"],
                        "cited_as": [c[0][:600] for c in contexts],
                        "candidates_in_library": [self._brief(db, c) for c in candidates[:5]],
                    }
                )
        if suggest:
            for item in out[:10]:
                item["candidates_outside"] = found = {}
                for name, suggest in (
                    ("crossref", lambda i: self.sources.crossref_suggest(text.plain(i["entry"]))),
                    ("zbmath", lambda i: self.sources.zbmath_suggest(i["guessed_title"] or "")),
                ):
                    try:
                        found[name] = [_meta(m) for m in suggest(item)]
                    except SourceError as e:
                        found[name] = f"not available: {e}"
        return {"total": total, "unresolved": out}

    def resolve(
        self, ref_id: int, action: str, reason: str, decided_by: str,
        paper_id: int | None = None, title: str | None = None, authors: list[str] | None = None,
        year: int | None = None, identifier: str | None = None,
    ) -> dict:  # fmt: skip
        if not reason.strip():
            raise LibraryError("a decision needs a reason")
        with self.db.write() as db:
            ref = db.execute("SELECT * FROM refs WHERE id = ?", (ref_id,)).fetchone()
            if not ref:
                raise LibraryError(f"there is no reference {ref_id}")
            if action == "match":
                if paper_id is None:
                    raise LibraryError("action “match” needs a paper_id")
                paper_id = self._require(db, paper_id)["id"]
            elif action == "new":
                title = title or (ref["title"] if ref["title_sure"] else None)
                if not title:
                    raise LibraryError("action “new” needs the title, it was not recognised in the entry")
                ids = text.identifiers(identifier or "")
                if identifier and not ids:
                    raise LibraryError(f"“{identifier}” is neither an arXiv ID nor a DOI")
                for kind, value in ids.items():
                    if owner := self._owner(db, kind, value):
                        raise LibraryError(f"{kind} {value} is already paper {owner}. Use action “match” with it.")
                meta = Meta(title, authors or json.loads(ref["authors"]), year or ref["year"], ids=ids)
                paper_id = self._new_paper(db, meta, verified=True)
            elif action == "ignore":
                paper_id = None
            else:
                raise LibraryError("action must be match, new or ignore")
            db.execute("UPDATE decisions SET undone_at = datetime('now') WHERE fingerprint = ? AND undone_at IS NULL", (ref["fingerprint"],))
            decision_id = db.execute(
                "INSERT INTO decisions (action, fingerprint, paper_id, decided_by, reason) VALUES (?, ?, ?, ?, ?)",
                (action, ref["fingerprint"], paper_id, decided_by, reason.strip()),
            ).lastrowid
            changed = db.execute(
                "UPDATE refs SET status = ?, paper_id = ?, reason = ?, decision_id = ? WHERE fingerprint = ?",
                ("ignored" if action == "ignore" else "matched", paper_id, f"decided by {decided_by}: {reason.strip()}", decision_id, ref["fingerprint"]),
            ).rowcount
        return {"decision_id": decision_id, "ref_id": ref_id, "paper_id": paper_id, "references_settled": changed, "others_now_clear": self.rematch()}

    def merge(self, keep: int, drop: int, reason: str, decided_by: str) -> dict:
        """Two records of one work. Their documents stay separate, theorem numbers can differ."""
        if not reason.strip():
            raise LibraryError("a decision needs a reason")
        with self.db.write() as db:
            keep, drop = self._require(db, keep)["id"], self._require(db, drop)["id"]
            if keep == drop:
                raise LibraryError("these are the same paper already")
            moved: dict[str, list] = {}
            for table in ("documents", "refs", "notes", "jobs"):
                moved[table] = [r[0] for r in db.execute(f"SELECT id FROM {table} WHERE paper_id = ?", (drop,))]
            moved["identifiers"] = [list(r) for r in db.execute("SELECT kind, value FROM identifiers WHERE paper_id = ?", (drop,))]
            moved["tags"] = [
                r[0] for r in db.execute("SELECT tag FROM tags WHERE paper_id = ? AND tag NOT IN (SELECT tag FROM tags WHERE paper_id = ?)", (drop, keep))
            ]
            self._move(db, moved, drop, keep)
            db.execute("UPDATE papers SET merged_into = ? WHERE id = ?", (keep, drop))
            self._index_paper(db, drop)
            decision_id = db.execute(
                "INSERT INTO decisions (action, paper_id, decided_by, reason, details) VALUES ('merge', ?, ?, ?, ?)",
                (keep, decided_by, reason.strip(), json.dumps({"drop": drop, "moved": moved})),
            ).lastrowid
            paper = self._brief(db, keep)
        return {"decision_id": decision_id, "paper": paper, "references_resolved_by_this": self.rematch()}

    @staticmethod
    def _move(db: sqlite3.Connection, moved: dict[str, list], source: int, target: int) -> None:
        for table in ("documents", "refs", "notes", "jobs"):
            db.executemany(f"UPDATE {table} SET paper_id = ? WHERE id = ? AND paper_id = ?", [(target, i, source) for i in moved[table]])
        db.executemany(
            "UPDATE identifiers SET paper_id = ? WHERE kind = ? AND value = ? AND paper_id = ?", [(target, *i, source) for i in moved["identifiers"]]
        )
        db.executemany("UPDATE OR IGNORE tags SET paper_id = ? WHERE tag = ? AND paper_id = ?", [(target, t, source) for t in moved["tags"]])
        for document_id in moved["documents"]:
            db.execute("UPDATE search SET paper_id = ? WHERE section_id IN (SELECT id FROM sections WHERE document_id = ?)", (target, document_id))
        for note_id in moved["notes"]:
            db.execute("UPDATE search SET paper_id = ? WHERE note_id = ?", (target, note_id))

    def undo(self, decision_id: int) -> dict:
        with self.db.write() as db:
            d = db.execute("SELECT * FROM decisions WHERE id = ? AND undone_at IS NULL", (decision_id,)).fetchone()
            if not d:
                raise LibraryError(f"there is no active decision {decision_id}")
            db.execute("UPDATE decisions SET undone_at = datetime('now') WHERE id = ?", (decision_id,))
            if d["action"] == "merge":
                details = json.loads(d["details"])
                drop = details["drop"]
                target = db.execute("SELECT merged_into FROM papers WHERE id = ?", (drop,)).fetchone()
                if not target:
                    raise LibraryError("one of the merged papers was removed since, this cannot be undone")
                self._move(db, details["moved"], resolve_merge(db, drop), drop)
                db.execute("UPDATE papers SET merged_into = NULL WHERE id = ?", (drop,))
                self._index_paper(db, drop)
                return {"undone": decision_id, "separate_again": [self._brief(db, d["paper_id"]), self._brief(db, drop)]}
            reopened = db.execute(
                "UPDATE refs SET status = 'unresolved', paper_id = NULL, reason = ? WHERE decision_id = ?",
                (f"decision {decision_id} was undone", decision_id),
            ).rowcount
            if d["action"] == "new" and d["paper_id"]:
                tables = ("refs", "documents", "notes", "tags")
                used = " UNION ".join([f"SELECT 1 FROM {t} WHERE paper_id = ?1" for t in tables] + ["SELECT 1 FROM papers WHERE merged_into = ?1"])
                if not db.execute(used, (d["paper_id"],)).fetchone():
                    db.execute("DELETE FROM search WHERE paper_id = ?", (d["paper_id"],))
                    db.execute("DELETE FROM papers WHERE id = ?", (d["paper_id"],))
        return {"undone": decision_id, "references_open_again": reopened}

    def decisions(self, limit: int) -> list[dict]:
        with self.db.read() as db:
            rows = db.execute(
                "SELECT id AS decision_id, action, paper_id, decided_by, reason, created_at, undone_at,"
                " (SELECT raw FROM refs WHERE refs.fingerprint = decisions.fingerprint LIMIT 1) AS entry FROM decisions ORDER BY id DESC LIMIT ?",
                (limit,),
            )
            return [dict(r) for r in rows]

    # --- graph -------------------------------------------------------------------------------------------------

    def references(self, paper_id: int) -> list[dict]:
        with self.db.read() as db:
            pid = self._require(db, paper_id)["id"]
            out, seen = [], set()
            for r in db.execute("SELECT r.* FROM refs r JOIN documents d ON d.id = r.document_id WHERE d.paper_id = ? ORDER BY d.id DESC, r.pos", (pid,)):
                same = r["paper_id"] or r["fingerprint"]
                if same in seen:
                    continue
                seen.add(same)
                item = {"ref_id": r["id"], "key": r["key"], "status": r["status"], "reason": r["reason"]}
                item |= {"paper": self._brief(db, r["paper_id"])} if r["paper_id"] else {"entry": r["raw"]}
                out.append(item)
            return out

    @staticmethod
    def _citing(db: sqlite3.Connection, paper_id: int) -> list[int]:
        return [r[0] for r in db.execute("SELECT DISTINCT d.paper_id FROM refs r JOIN documents d ON d.id = r.document_id WHERE r.paper_id = ?", (paper_id,))]

    def cited_by(self, paper_id: int) -> list[dict]:
        with self.db.read() as db:
            pid = self._require(db, paper_id)["id"]
            out = []
            for other in self._citing(db, pid):
                rows = db.execute(
                    "SELECT s.number, s.title, c.context FROM citations c JOIN refs r ON r.id = c.ref_id JOIN documents d ON d.id = r.document_id"
                    " JOIN sections s ON s.id = c.section_id WHERE r.paper_id = ? AND d.paper_id = ? ORDER BY d.id DESC, s.pos LIMIT 5",
                    (pid, other),
                )
                where = [{"section": f"{r[0]} {r[1]}".strip(), "sentence": r[2][:600]} for r in rows]
                out.append(self._brief(db, other) | {"cited_in": where})
            return out

    def cited_by_outside(self, paper_id: int, limit: int) -> dict:
        """Who cites a paper according to OpenCitations, newest first. Nothing is added to the library."""
        with self.db.read() as db:
            pid = self._require(db, paper_id)["id"]
            dois = [r[0] for r in db.execute("SELECT value FROM identifiers WHERE paper_id = ? AND kind = 'doi'", (pid,))]
        if not dois and (doi := self._find_doi(pid)):
            dois = [doi]
        if not dois:
            raise LibraryError("OpenCitations needs a DOI and none was found for this paper. It may only be on arXiv.")
        citing = {doi: date for d in dois for doi, date in self.sources.citing_dois(d)}
        newest = sorted(citing, key=lambda d: citing[d], reverse=True)
        details = self.sources.crossref_many(newest[:limit])
        with self.db.read() as db:
            papers = [(_meta(details[d]) if d in details else {"ids": {"doi": d}}) | {"paper_id": self._owner(db, "doi", d)} for d in newest[:limit]]
        return {"total": len(newest), "shown": len(papers), "papers": papers}

    def path(self, a: int, b: int) -> dict:
        with self.db.read() as db:
            a, b = self._require(db, a)["id"], self._require(db, b)["id"]
            edges: dict[int, list[int]] = {}
            for x, y in db.execute("SELECT DISTINCT d.paper_id, r.paper_id FROM refs r JOIN documents d ON d.id = r.document_id WHERE r.paper_id IS NOT NULL"):
                edges.setdefault(x, []).append(y)
            for start, goal in ((a, b), (b, a)):
                came: dict[int, int | None] = {start: None}
                queue = deque([start])
                while queue:
                    x = queue.popleft()
                    if x == goal:
                        steps: list[int] = []
                        at: int | None = x
                        while at is not None:
                            steps.append(at)
                            at = came[at]
                        return {"found": True, "each_cites_the_next": [self._brief(db, p) for p in reversed(steps)]}
                    for y in edges.get(x, []):
                        if y not in came:
                            came[y] = x
                            queue.append(y)
        return {"found": False, "note": "only papers with text have known references"}

    def most_cited_missing(self, limit: int) -> list[dict]:
        with self.db.read() as db:
            rows = db.execute(
                "SELECT r.paper_id, count(DISTINCT d.paper_id) AS n FROM refs r JOIN documents d ON d.id = r.document_id"
                " WHERE r.paper_id IS NOT NULL AND r.paper_id NOT IN (SELECT paper_id FROM documents) GROUP BY r.paper_id ORDER BY n DESC, r.paper_id LIMIT ?",
                (limit,),
            ).fetchall()
            return [self._brief(db, r[0]) | {"cited_by_papers": r[1]} for r in rows]

    # --- search ------------------------------------------------------------------------------------------------

    def search(self, query: str, paper_id: int | None, tag: str | None, limit: int) -> dict:
        terms = [text.plain(p or w) for p, w in re.findall(r'"([^"]+)"|([^\s"]+)', query)]
        terms = [" ".join(re.findall(r"\w+", t.replace("_", " "))) for t in terms]
        terms = [f'"{t}"' for t in terms if t]
        if not terms:
            raise LibraryError("the search has no words")
        where, args = "", []
        with self.db.read() as db:
            if paper_id is not None:
                where += " AND paper_id = ?"
                args.append(self._require(db, paper_id)["id"])
            if tag:
                where += " AND paper_id IN (SELECT paper_id FROM tags WHERE tag = ?)"
                args.append(_tag(tag))
            sql = f"SELECT *, snippet(search, 1, '**', '**', ' … ', 48) AS hit FROM search WHERE search MATCH ?{where} ORDER BY bm25(search, 4, 1) LIMIT ?"
            rows = db.execute(sql, (" AND ".join(terms), *args, limit * 5)).fetchall()
            loose = not rows and len(terms) > 1
            if loose:
                rows = db.execute(sql, (" OR ".join(terms), *args, limit * 5)).fetchall()
            hits, per_paper = [], {}
            for r in rows:
                n = per_paper[r["paper_id"]] = per_paper.get(r["paper_id"], 0) + 1
                if len(hits) == limit or (paper_id is None and n > 3):
                    continue
                item = {"found_in": r["kind"], "snippet": r["hit"], "paper": self._brief(db, r["paper_id"])}
                if r["section_id"]:
                    s = db.execute("SELECT * FROM sections WHERE id = ?", (r["section_id"],)).fetchone()
                    item |= {"document_id": s["document_id"], "section": f"#{s['pos']}", "heading": f"{s['number']} {s['title']}".strip(), "start": r["start"]}
                hits.append(item)
        return {"hits": hits} | ({"note": "no text has all words, these have some of them"} if loose and hits else {})

    def search_arxiv(self, query: str, limit: int) -> list[dict]:
        found = self.sources.arxiv_search(query, limit)
        with self.db.read() as db:
            return [_meta(m) | {"abstract": m.abstract, "paper_id": self._owner(db, "arxiv", m.ids["arxiv"])} for m in found]

    # --- notes, tags, export -----------------------------------------------------------------------------------

    def add_note(self, paper_id: int, body: str) -> dict:
        if not body.strip():
            raise LibraryError("the note is empty")
        with self.db.write() as db:
            p = self._require(db, paper_id)
            note_id = db.execute("INSERT INTO notes (paper_id, body) VALUES (?, ?)", (p["id"], body)).lastrowid
            db.execute("INSERT INTO search (title, body, kind, paper_id, note_id) VALUES ('', ?, 'note', ?, ?)", (text.plain(body), p["id"], note_id))
        return {"note_id": note_id, "paper": p["title"]}

    def delete_note(self, note_id: int) -> dict:
        with self.db.write() as db:
            r = db.execute("DELETE FROM notes WHERE id = ? RETURNING body", (note_id,)).fetchone()
            if not r:
                raise LibraryError(f"there is no note {note_id}")
            db.execute("DELETE FROM search WHERE note_id = ?", (note_id,))
        return {"deleted": r[0]}

    def set_tags(self, paper_id: int, add: list[str], remove: list[str]) -> dict:
        with self.db.write() as db:
            pid = self._require(db, paper_id)["id"]
            db.executemany("INSERT OR IGNORE INTO tags VALUES (?, ?)", [(pid, _tag(t)) for t in add])
            db.executemany("DELETE FROM tags WHERE paper_id = ? AND tag = ?", [(pid, _tag(t)) for t in remove])
            return {"paper_id": pid, "tags": [r[0] for r in db.execute("SELECT tag FROM tags WHERE paper_id = ? ORDER BY tag", (pid,))]}

    def _chosen(self, db: sqlite3.Connection, paper_ids: list[int], tag: str | None) -> list[int]:
        """These papers, those with a tag, or all with text."""
        if paper_ids:
            return list(dict.fromkeys(self._require(db, p)["id"] for p in paper_ids))
        if tag:
            return [r[0] for r in db.execute("SELECT paper_id FROM tags WHERE tag = ? ORDER BY paper_id", (_tag(tag),))]
        return [r[0] for r in db.execute("SELECT DISTINCT paper_id FROM documents ORDER BY paper_id")]

    def _complete(self, ids: list[int]) -> str | None:
        """Look up volume, pages and the published version where they are missing. Returns a warning if that failed."""
        if not self.sources.lookups:
            return "outside lookups are switched off, so volumes and pages may be missing"
        with self.db.read() as db:
            marks = ",".join("?" * len(ids))
            rows = db.execute(f"SELECT id, csl FROM papers WHERE id IN ({marks})", ids).fetchall()
            dois = {r["paper_id"]: r["value"] for r in db.execute(f"SELECT * FROM identifiers WHERE kind = 'doi' AND paper_id IN ({marks})", ids)}
        # A preprint can be published later, so look again after a month.
        month = (datetime.now() - timedelta(days=30)).isoformat()
        todo = [r["id"] for r in rows if (c := json.loads(r["csl"])).get("type") is None and c.get("looked_up", "") < month]
        try:
            found = self.sources.crossref_many(sorted({dois[p] for p in todo if p in dois}))
            for p in [p for p in todo if p not in dois][:MAX_LOOKUPS]:
                if not self._find_doi(p):
                    self._set_csl(p, {"looked_up": datetime.now().isoformat()})
        except SourceError as e:
            return f"some details could not be looked up: {e}"
        for p in todo:
            if p in dois:
                self._set_csl(p, found[dois[p]].csl if dois[p] in found else {"looked_up": datetime.now().isoformat()})
        left = len([p for p in todo if p not in dois]) - MAX_LOOKUPS
        return f"{left} papers were not looked up yet, call again for them" if left > 0 else None

    def _set_csl(self, paper_id: int, csl: dict) -> None:
        with self.db.write() as db:
            db.execute("UPDATE papers SET csl = ? WHERE id = ?", (json.dumps(csl), paper_id))

    def _csl_item(self, db: sqlite3.Connection, paper_id: int) -> tuple[dict, list[str]]:
        """A paper for a citation style, and what is missing or uncertain about it."""
        p, authors = self._require(db, paper_id), self._authors(db, paper_id)
        ids = {r["kind"]: r["value"] for r in db.execute("SELECT * FROM identifiers WHERE paper_id = ? ORDER BY value DESC", (paper_id,))}
        csl = {k: v for k, v in json.loads(p["csl"]).items() if k != "looked_up"}
        year = csl.pop("year", None) or p["year"]
        title = p["title"]
        if (subtitle := csl.pop("subtitle", None)) and text.norm(subtitle) not in text.norm(title):
            title += f": {subtitle}"
        item = {"id": str(paper_id), "type": "document", "title": title, "author": [citing.name(a) for a in authors]} | csl
        if year:
            item["issued"] = {"date-parts": [[int(year)]]}
        if "doi" in ids:
            item["DOI"] = ids["doi"]
        elif "arxiv" in ids and "type" not in csl:
            item |= {"type": "article", "publisher": "arXiv", "number": f"arXiv:{ids['arxiv']}", "DOI": f"10.48550/arXiv.{ids['arxiv']}"}
        if p["venue"] and item["type"] == "document":
            item["container-title"] = p["venue"]
        check = [f"no {what}" for what, there in (("authors", authors), ("year", year)) if not there]
        if not p["verified"] and "type" not in csl:
            check.append("known only from another paper's reference list, compare it with the original")
        elif item["type"] == "document":
            check.append("journal or publisher unknown")
        elif item["type"] == "article-journal" and not ({"volume", "page", "number"} & item.keys()):
            check.append("no volume or pages, it may have appeared online only so far")
        return item, check

    def cite(self, paper_ids: list[int], tag: str | None, style: str) -> dict:
        with self.db.read() as db:
            ids = self._chosen(db, paper_ids, tag)
        if not ids:
            raise LibraryError("there are no papers to cite")
        if len(ids) > 200:
            raise LibraryError("these are more than 200 papers, choose some with paper_ids or a tag")
        warning = self._complete(ids)
        with self.db.read() as db:
            items = {str(p): self._csl_item(db, p) for p in ids}
        try:
            rendered = citing.render([i for i, _ in items.values()], style)
        except citing.UnknownStyle as e:
            raise LibraryError(str(e)) from e
        references = [
            {"paper_id": int(r["id"]), "reference": r["reference"], "in_text": r["in_text"]} | ({"check": c} if (c := items[r["id"]][1]) else {})
            for r in rendered
        ]
        return {"style": style, "references": references} | ({"warning": warning} if warning else {})

    def bibtex(self, paper_ids: list[int], tag: str | None) -> str:
        with self.db.read() as db:
            ids = self._chosen(db, paper_ids, tag)
        self._complete(ids) if ids else None
        with self.db.read() as db:
            out, used = [], set()
            for pid in ids:
                item, _ = self._csl_item(db, pid)
                authors = self._authors(db, pid)
                year = item["issued"]["date-parts"][0][0] if "issued" in item else ""
                word = next((w for w in text.norm(item["title"]).split() if len(w) > 3), "paper")
                key = base = f"{text.surname(authors[0]) if authors else 'anon'}{year}{word}"
                n = 0
                while key in used:
                    n += 1
                    key = f"{base}{chr(96 + n)}" if n < 27 else f"{base}{n}"
                used.add(key)
                f = {"title": "{" + _bibtex(item["title"]) + "}", "author": " and ".join(map(_bibtex, authors)), "year": year}
                kind, venue = _BIBTEX_TYPES.get(item["type"], ("misc", "howpublished"))
                f[venue] = _bibtex(item.get("container-title", ""))
                f |= {"volume": item.get("volume"), "number": item.get("issue"), "pages": item.get("page", "").replace("-", "--")}
                f["publisher"] = _bibtex(item.get("publisher", "")) if kind != "misc" else ""
                for r in db.execute("SELECT * FROM identifiers WHERE paper_id = ? ORDER BY value DESC", (pid,)):
                    f |= {"doi": r["value"]} if r["kind"] == "doi" else {"eprint": r["value"], "archiveprefix": "arXiv"}
                fields = ",\n".join(f"  {k} = {{{v}}}" for k, v in f.items() if v)
                out.append(f"@{kind}{{{key},\n{fields}\n}}")
        return "\n\n".join(out)

    def backup(self) -> dict:
        target = self.dir / "backups" / f"library-{datetime.now():%Y%m%d-%H%M%S}.sqlite3"
        if target.exists():
            raise LibraryError("a backup was made this second already")
        self.db.backup(target)
        return {"file": f"backups/{target.name}", "bytes": target.stat().st_size}

    def status(self) -> dict:
        with self.db.read() as db:
            one = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731
            return {
                "papers_with_text": one("SELECT count(DISTINCT paper_id) FROM documents"),
                "papers_known_from_references": one("SELECT count(*) FROM papers WHERE merged_into IS NULL AND id NOT IN (SELECT paper_id FROM documents)"),
                "references": dict(db.execute("SELECT status, count(*) FROM refs GROUP BY status").fetchall()),
                "jobs": dict(db.execute("SELECT state, count(*) FROM jobs GROUP BY state").fetchall()),
                "failed_jobs": [
                    {"paper": self._brief(db, r["paper_id"]), "why": r["message"]}
                    for r in db.execute("SELECT * FROM jobs WHERE state = 'failed' ORDER BY id DESC LIMIT 20")
                ],
                "pdfs_in_inbox": sorted(str(p.relative_to(self.dir / "inbox")) for p in (self.dir / "inbox").rglob("*.pdf"))[:50],
                "outside_lookups": "on" if self.sources.lookups else "off (only arXiv is used)",
            }

    # --- background downloads ----------------------------------------------------------------------------------

    def expand(self, paper_id: int, limit: int) -> dict:
        with self.db.write() as db:
            pid = self._require(db, paper_id)["id"]
            rows = db.execute(
                "SELECT DISTINCT r.paper_id FROM refs r JOIN documents d ON d.id = r.document_id WHERE d.paper_id = ? AND r.paper_id IS NOT NULL"
                " AND r.paper_id NOT IN (SELECT paper_id FROM documents) AND r.paper_id NOT IN (SELECT paper_id FROM jobs WHERE state IN ('queued', 'running'))"
                " LIMIT ?",
                (pid, limit),
            ).fetchall()
            db.executemany("INSERT INTO jobs (paper_id) VALUES (?)", [(r[0],) for r in rows])
        return {"queued": len(rows), "note": "downloads run in the background, about 10 seconds each. See library_status."}

    def run_next_job(self) -> bool:
        with self.db.write() as db:
            job = db.execute(
                "UPDATE jobs SET state = 'running' WHERE id = (SELECT id FROM jobs WHERE state = 'queued' ORDER BY id LIMIT 1) RETURNING id, paper_id"
            ).fetchone()
        if not job:
            return False
        try:
            state, message = "done", self._fetch(job["paper_id"])
        except (LibraryError, SourceError, ValueError) as e:
            state, message = "failed", str(e)
        except Exception as e:  # one broken paper must not stop the queue
            state, message = "failed", f"unexpected {type(e).__name__}: {e}"
        with self.db.write() as db:
            db.execute("UPDATE jobs SET state = ?, message = ?, finished_at = datetime('now') WHERE id = ?", (state, message, job["id"]))
        return True

    def work(self, stop: threading.Event) -> None:
        """The queue. Only the HTTP server runs it, stdio sessions just add to it."""
        with self.db.write() as db:
            db.execute("UPDATE jobs SET state = 'queued' WHERE state = 'running'")
        while not stop.is_set():
            if not self.run_next_job():
                stop.wait(2)

    def _fetch(self, paper_id: int) -> str:
        with self.db.read() as db:
            p = self._require(db, paper_id)
            if db.execute("SELECT 1 FROM documents WHERE paper_id = ?", (p["id"],)).fetchone():
                return "was added already"
            authors = self._authors(db, p["id"])
            r = db.execute("SELECT value FROM identifiers WHERE paper_id = ? AND kind = 'arxiv'", (p["id"],)).fetchone()
        if not r:
            meta = self._find_on_arxiv(p["title"], authors, p["year"])
            if not meta:
                raise LibraryError("not found on arXiv, add its PDF")
            self._attach_arxiv(p["id"], meta)
            r = [meta.ids["arxiv"]]
        added = self.add_arxiv(r[0])
        return f"added as paper {added['paper_id']}"

    def _find_on_arxiv(self, title: str, authors: list[str], year: int | None) -> Meta | None:
        return _same_work(self.sources.arxiv_by_title(title), title, authors, year)

    def _find_doi(self, paper_id: int) -> str | None:
        """arXiv often does not know that a paper was published since."""
        with self.db.read() as db:
            p, authors = self._require(db, paper_id), self._authors(db, paper_id)
        found = self.sources.crossref_suggest(f"{', '.join(authors[:5])}. {p['title']}. {p['year'] or ''}", 5)
        meta = _same_work(found, p["title"], authors, p["year"])
        if not meta:
            return None
        with self.db.write() as db:
            if self._owner(db, "doi", meta.ids["doi"]) not in (None, paper_id):
                return None
            db.execute("INSERT OR IGNORE INTO identifiers VALUES ('doi', ?, ?)", (meta.ids["doi"], paper_id))
            db.execute("UPDATE papers SET csl = ? WHERE id = ?", (json.dumps(meta.csl), paper_id))
        return meta.ids["doi"]

    def _attach_arxiv(self, paper_id: int, meta: Meta) -> None:
        with self.db.write() as db:
            owner = self._owner(db, "arxiv", meta.ids["arxiv"])
            if owner and owner != paper_id:
                raise LibraryError(f"its arXiv version is already paper {owner}. If they are the same work, merge {owner} and {paper_id}.")
            db.execute("INSERT OR IGNORE INTO identifiers VALUES ('arxiv', ?, ?)", (meta.ids["arxiv"], paper_id))


def _same_work(found: list[Meta], title: str, authors: list[str], year: int | None) -> Meta | None:
    """The first result whose title, authors and year leave no doubt."""
    surnames = [s for s in map(text.surname, authors) if s]
    for m in found:
        theirs = Entry("", ", ".join(m.authors), m.title, True, m.authors)
        close = not (m.year and year) or abs(m.year - year) <= MAX_YEARS_APART
        if similarity(title, m.title) == 1.0 and authors_agree(surnames, theirs) and close:
            return m
    return None


def _squash(s: str) -> str:
    return "".join(s.split())


def _tag(s: str) -> str:
    s = "-".join(s.lower().split())
    if not s:
        raise LibraryError("a tag cannot be empty")
    return s


def _meta(m: Meta) -> dict:
    return {"title": m.title, "authors": m.authors[:8], "year": m.year, "venue": m.venue, "ids": m.ids}


def _bibtex(s: str) -> str:
    return re.sub(r"(?<!\\)([&%#_])", r"\\\1", s)


def _chunks(body: str) -> list[tuple[int, str]]:
    """Pieces of about CHUNK characters that end at paragraphs where possible, with their position."""
    out, start = [], 0
    while start < len(body):
        end = min(len(body), start + CHUNK)
        if end < len(body):
            stop = max(body.rfind("\n\n", start + CHUNK // 3, end), 0) or max(body.rfind(". ", start + CHUNK // 3, end), 0)
            stop = stop or max(body.rfind(" ", start + CHUNK // 3, end), 0)
            end = stop + 1 if stop else end
        if body[start:end].strip():
            out.append((start, body[start:end]))
        start = end
    return out


def _used_macros(body: str, macros: dict[str, str]) -> dict[str, str]:
    """The authors' own commands in this text, and those that their definitions need."""
    used: dict[str, str] = {}
    todo = [body]
    while todo:
        for name in re.findall(r"\\([A-Za-z]+)", todo.pop()):
            if name in macros and name not in used:
                used[name] = macros[name]
                todo.append(macros[name])
    return used
