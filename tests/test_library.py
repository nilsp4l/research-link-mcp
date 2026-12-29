import sqlite3

import pytest
from conftest import refs

from research_link.bib import parse_entry
from research_link.library import Library, LibraryError
from research_link.matching import match


def test_add_reads_source_and_settles_references(lib, first):
    assert first["title"] == "Circuit Bounds for Everyone" and first["read_from"] == "latex"
    r = refs(lib, first["paper_id"])
    assert r["KL80"]["status"] == "matched" and r["KL80"]["paper"]["year"] == 1980
    assert r["Good"]["paper"]["ids"] == {"arxiv": "2001.00002"}
    assert r["Wrong"]["status"] == "unresolved" and "Galaxies" in r["Wrong"]["reason"]
    assert r["Vague"]["status"] == "unresolved"
    assert "hidden" not in r


def test_adding_twice_does_not_duplicate(lib, first):
    again = lib.add("arXiv:2101.00001v1")
    assert again["already_in_library"] and again["paper_id"] == first["paper_id"]
    assert lib.papers(None, True, 10, 0)["total"] == 1


def test_section_is_exact_and_explains_macros(lib, first):
    s = lib.section(first["paper_id"], "1.1", 0, 1000, None)
    assert r"If $\SAT \in P/poly$" in s["text"] and s["macros"] == {"SAT": r"\newcommand{\SAT}{\mathsf{SAT}}"}
    assert lib.section(first["paper_id"], "A", 0, 1000, None)["heading"] == "A Extra"
    part = lib.section(first["paper_id"], "1", 0, 10, None)
    assert part["next_start"] == 10
    with pytest.raises(LibraryError, match="Introduction"):
        lib.section(first["paper_id"], "9", 0, 100, None)


def test_search(lib, first):
    hit = lib.search("erdos hierarchy", None, None, 5)["hits"][0]
    s = lib.section(hit["paper"]["paper_id"], hit["section"], hit["start"], 500, hit["document_id"])
    assert "collapses" in s["text"]
    assert lib.search('"hierarchy collapses"', None, None, 5)["hits"]
    assert not lib.search('"collapses hierarchy"', None, None, 5)["hits"]
    assert "note" in lib.search("hierarchy zebra", None, None, 5)
    for odd in ('"', "a AND (", "NEAR(", "x*", "\\", "-"):
        try:
            lib.search(odd, None, None, 5)
        except LibraryError:
            pass


def test_reference_becomes_the_paper_when_it_is_added(lib, first):
    stub = refs(lib, first["paper_id"])["Good"]["paper"]["paper_id"]
    added = lib.add("2001.00002")
    assert added["paper_id"] == stub and added["has_text"]
    # It cites the first paper by title only, with the same first author.
    assert refs(lib, stub)["x"]["paper"]["paper_id"] == first["paper_id"]
    assert [p["paper_id"] for p in lib.cited_by(first["paper_id"])] == [stub]
    assert lib.cited_by(first["paper_id"])[0]["cited_in"][0]["sentence"] == r"As shown before \cite{x}."
    assert lib.path(stub, first["paper_id"])["found"]


def test_decision_is_reused_and_can_be_undone(lib, first):
    vague = refs(lib, first["paper_id"])["Vague"]["ref_id"]
    done = lib.resolve(vague, "ignore", "not a paper", "user")
    later = lib.add("2202.00004")
    assert refs(lib, later["paper_id"])["v"]["status"] == "ignored"
    assert lib.undo(done["decision_id"])["references_open_again"] >= 1
    assert refs(lib, first["paper_id"])["Vague"]["status"] == "unresolved"
    lib.rematch()
    assert refs(lib, first["paper_id"])["Vague"]["status"] == "unresolved"


def test_resolve_new_match_and_errors(lib, first):
    wrong = refs(lib, first["paper_id"])["Wrong"]["ref_id"]
    new = lib.resolve(wrong, "new", "the ID has a typo", "claude")
    assert refs(lib, first["paper_id"])["Wrong"]["paper"]["title"] == "Sorting with a wrong identifier"
    lib.resolve(wrong, "match", "user knows better", "user", paper_id=first["paper_id"])
    assert refs(lib, first["paper_id"])["Wrong"]["paper"]["paper_id"] == first["paper_id"]
    assert new["paper_id"] != first["paper_id"]
    for bad in (dict(action="match"), dict(action="match", paper_id=999), dict(action="new", identifier="2001.00002")):
        with pytest.raises(LibraryError):
            lib.resolve(wrong, reason="x", decided_by="user", **bad)


def test_merge_and_undo(lib, first):
    other = lib.add("2202.00004")["paper_id"]
    lib.add_note(other, "remember the zebra lemma")
    m = lib.merge(first["paper_id"], other, "same work", "user")
    paper = lib.paper(other)
    assert paper["paper_id"] == first["paper_id"] and len(paper["documents"]) == 2
    assert lib.search("zebra", None, None, 5)["hits"][0]["paper"]["paper_id"] == first["paper_id"]
    lib.undo(m["decision_id"])
    assert len(lib.paper(first["paper_id"])["documents"]) == 1 and lib.paper(other)["notes"]
    assert lib.search("zebra", None, None, 5)["hits"][0]["paper"]["paper_id"] == other


def test_doi_finds_the_arxiv_version(lib):
    p = lib.add("https://doi.org/10.1000/LAT")
    assert p["has_text"] and p["ids"] == {"doi": "10.1000/lat", "arxiv": "1905.00005"}
    closed = lib.add("10.1000/closed")
    assert not closed["has_text"] and "inbox" in closed["text"]
    outside = lib.cited_by_outside(p["paper_id"], 5)
    assert outside["total"] == 1 and outside["papers"][0]["paper_id"] == closed["paper_id"]


def test_same_title_by_other_people_is_another_paper(lib, first):
    r = refs(lib, first["paper_id"])["KL80"]
    e = parse_entry("k", r"Z. Other. \newblock Some connections between nonuniform and uniform complexity classes. \newblock Press, 1981.")
    with lib.db.read() as db:
        assert match(db, e, {}).status == "new"
        e = parse_entry("k", r"R. Karp. \newblock Some connections between nonuniform and uniform complexity classes. \newblock Press, 2001.")
        assert match(db, e, {}).status == "unresolved"
        e = parse_entry("k", r"R. Karp, R. Lipton. \newblock Some connections between nonuniform and uniform complexity classes. \newblock J. X, 1982.")
        assert match(db, e, {}).paper_id == r["paper"]["paper_id"]


def test_plain_reference_with_short_title(lib, first):
    vague = refs(lib, first["paper_id"])["Vague"]["ref_id"]
    known = lib.resolve(vague, "new", "for the test", "user", title="Graph Theory", authors=["A. Bondy", "U. Murty"], year=2008)["paper_id"]
    with lib.db.read() as db:
        assert match(db, parse_entry("1", "A. Bondy and U. Murty, Graph Theory, Springer, 2008."), {}).paper_id == known
        for other in ("A. Bondy and U. Murty, Graph Theory, Springer, 1976.", "A. Bondy and U. Murty, Graph Theory with Applications, Springer, 2008."):
            assert match(db, parse_entry("1", other), {}).status == "unresolved"


def test_background_downloads(lib, first):
    assert lib.expand(first["paper_id"], 50)["queued"] == 2
    assert lib.expand(first["paper_id"], 50)["queued"] == 0
    while lib.run_next_job():
        pass
    s = lib.status()
    assert s["jobs"] == {"done": 1, "failed": 1} and "add its PDF" in s["failed_jobs"][0]["why"]


def test_outside_services_down(lib, web):
    web.down.add("api.crossref.org")
    assert lib.add("2101.00001")["has_text"]
    web.down.add("export.arxiv.org")
    with pytest.raises(Exception, match="HTTP 400"):
        lib.add("2202.00004")
    assert lib.papers(None, True, 10, 0)["total"] == 1


def test_survives_restart_and_backup(lib, first, tmp_path):
    again = Library(tmp_path / "state", tmp_path / "library")
    assert again.papers(None, True, 10, 0)["total"] == 1
    file = tmp_path / "library" / again.backup()["file"]
    assert sqlite3.connect(file).execute("SELECT count(*) FROM documents").fetchone()[0] == 1


def test_original_entry_never_changes(lib, first):
    with pytest.raises(sqlite3.IntegrityError), lib.db.write() as db:
        db.execute("UPDATE refs SET raw = 'x'")


def test_remove(lib, first):
    lib.add("2001.00002")  # cites the first paper
    assert lib.remove(first["paper_id"])["still_known_as_reference"]
    assert not lib.paper(first["paper_id"])["has_text"]
    assert not lib.search('"hierarchy collapses"', None, None, 5)["hits"]
    assert lib.add("2101.00001")["paper_id"] == first["paper_id"]


def test_tags_and_bibtex(lib, first):
    lib.set_tags(first["paper_id"], ["To Read"], [])
    assert lib.papers("to read", True, 10, 0)["total"] == 1
    b = lib.bibtex([], "to-read")
    assert "@misc{example2021circuit," in b and "eprint = {2101.00001}" in b


def test_inbox(lib, first, tmp_path):
    inbox = tmp_path / "library" / "inbox"
    (tmp_path / "secret.pdf").write_bytes(b"%PDF-1.4")
    for name in ("../../secret.pdf", str(tmp_path / "secret.pdf"), "missing.pdf"):
        with pytest.raises(LibraryError, match="no file"):
            lib.add_pdf(name)
    (inbox / "a.pdf").write_bytes(b"%PDF-1.4 broken")
    with pytest.raises(LibraryError, match="cannot read"):
        lib.add_pdf("a.pdf")
    (inbox / "b.pdf").write_bytes(b"hello")
    with pytest.raises(LibraryError, match="not a PDF"):
        lib.add_pdf("b.pdf")
