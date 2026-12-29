"""SQLite storage. One short connection per operation, so the HTTP server and stdio sessions can share the file."""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 2

SCHEMA = """
CREATE TABLE papers (              -- a work. Without a document it is a stub, known only from references
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    norm_title TEXT NOT NULL,
    year INTEGER,
    venue TEXT,
    abstract TEXT,
    csl TEXT NOT NULL DEFAULT '{}',        -- volume, pages and so on, for citations
    verified INTEGER NOT NULL DEFAULT 0,   -- metadata from arXiv, Crossref or the user, not from a reference
    merged_into INTEGER REFERENCES papers(id),
    added_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX papers_title ON papers(norm_title);
CREATE TABLE authors (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    pos INTEGER NOT NULL, name TEXT NOT NULL, surname TEXT NOT NULL,
    PRIMARY KEY (paper_id, pos)
);
CREATE TABLE identifiers (
    kind TEXT NOT NULL CHECK (kind IN ('arxiv', 'doi')), value TEXT NOT NULL,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    PRIMARY KEY (kind, value)
);
CREATE INDEX identifiers_paper ON identifiers(paper_id);
CREATE TABLE documents (           -- one version of a paper. Theorem numbers differ between versions
    id INTEGER PRIMARY KEY,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, source TEXT NOT NULL UNIQUE, file TEXT NOT NULL,
    macros TEXT NOT NULL DEFAULT '{}', warnings TEXT NOT NULL DEFAULT '[]',
    added_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX documents_paper ON documents(paper_id);
CREATE TABLE sections (
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    pos INTEGER NOT NULL, level INTEGER NOT NULL, number TEXT NOT NULL, title TEXT NOT NULL, body TEXT NOT NULL
);
CREATE INDEX sections_document ON sections(document_id, pos);
CREATE TABLE decisions (           -- what the user or Claude decided about unclear references
    id INTEGER PRIMARY KEY,
    action TEXT NOT NULL CHECK (action IN ('match', 'new', 'ignore', 'merge')),
    fingerprint TEXT, paper_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
    decided_by TEXT NOT NULL CHECK (decided_by IN ('user', 'claude')),
    reason TEXT NOT NULL, details TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL DEFAULT (datetime('now')), undone_at TEXT
);
CREATE INDEX decisions_fingerprint ON decisions(fingerprint) WHERE undone_at IS NULL;
CREATE TABLE refs (                -- one bibliography entry. raw is exactly what the paper says and never changes
    id INTEGER PRIMARY KEY,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    pos INTEGER NOT NULL, key TEXT NOT NULL, raw TEXT NOT NULL,
    title TEXT, title_sure INTEGER NOT NULL, authors TEXT NOT NULL, year INTEGER, venue TEXT, ids TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('matched', 'unresolved', 'ignored')),
    paper_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,
    reason TEXT NOT NULL, decision_id INTEGER REFERENCES decisions(id)
);
CREATE TRIGGER refs_raw_is_fixed BEFORE UPDATE OF raw ON refs BEGIN SELECT raise(ABORT, 'refs.raw never changes'); END;
CREATE INDEX refs_document ON refs(document_id);
CREATE INDEX refs_paper ON refs(paper_id);
CREATE INDEX refs_open ON refs(status) WHERE status = 'unresolved';
CREATE INDEX refs_fingerprint ON refs(fingerprint);
CREATE TABLE citations (
    ref_id INTEGER NOT NULL REFERENCES refs(id) ON DELETE CASCADE,
    section_id INTEGER NOT NULL REFERENCES sections(id) ON DELETE CASCADE, context TEXT NOT NULL
);
CREATE INDEX citations_ref ON citations(ref_id);
CREATE INDEX citations_section ON citations(section_id);
CREATE TABLE notes (
    id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    body TEXT NOT NULL, created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE tags (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE, tag TEXT NOT NULL, PRIMARY KEY (paper_id, tag)
);
CREATE TABLE jobs (
    id INTEGER PRIMARY KEY, paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    state TEXT NOT NULL DEFAULT 'queued' CHECK (state IN ('queued', 'running', 'done', 'failed')),
    message TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT (datetime('now')), finished_at TEXT
);
CREATE VIRTUAL TABLE search USING fts5(
    title, body, kind UNINDEXED, paper_id UNINDEXED, section_id UNINDEXED, note_id UNINDEXED, start UNINDEXED,
    tokenize = "porter unicode61 remove_diacritics 2"
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        with self._open() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("BEGIN IMMEDIATE")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version == 0:
                for statement in _statements(SCHEMA):
                    db.execute(statement)
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")
            elif version == 1:
                db.execute("ALTER TABLE papers ADD COLUMN csl TEXT NOT NULL DEFAULT '{}'")
                db.execute("PRAGMA user_version = 2")
            elif version != SCHEMA_VERSION:
                raise RuntimeError(f"{path} has schema {version}, this program needs {SCHEMA_VERSION}")
            db.execute("COMMIT")

    @contextmanager
    def _open(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        try:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys = ON")
            yield db
        finally:
            db.close()

    @contextmanager
    def read(self) -> Iterator[sqlite3.Connection]:
        with self._open() as db:
            db.execute("BEGIN")
            yield db

    @contextmanager
    def write(self) -> Iterator[sqlite3.Connection]:
        with self._open() as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                yield db
            except BaseException:
                db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def backup(self, target: Path) -> None:
        with self._open() as db:
            db.execute("VACUUM INTO ?", (str(target),))


def _statements(script: str) -> Iterator[str]:
    part = ""
    for line in script.splitlines(keepends=True):
        part += line
        if sqlite3.complete_statement(part):
            yield part
            part = ""
