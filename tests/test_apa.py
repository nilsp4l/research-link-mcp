import json
import sqlite3

import pytest
from conftest import refs

from research_link import bib, citing, latex, pdf
from research_link.library import Library, LibraryError
from research_link.sources import _csl

APA = """as shown by Smith and Jones (2010). Others disagree (Beta et al., 2012).
References
American Psychiatric Association. (2013). Diagnostic manual (5th ed.). https://doi.org/10.1176/appi.books.
9780890425596
Beta, C. D., van der Berg, E., ... & Zeta, F. (2012,
July). Is a question a title? A study. Journal of Things, 12(3), 1-5. https://doi.org/10.1000/182
Hu, L. t., & Costa Jr, P. T. (1999). Two authors vs. one. Structural Models, 6(1), 1-55.
Smith, J. A., & Jones, B. (2010). Lists without numbers: A reader\u2019s guide. Psychology
Review, 3, 7\u20139.
Smith, J. A. (n.d.). Undated work. Unpublished manuscript.
"""


def test_apa_list():
    e = bib.split_reference_text(APA)
    assert [x.title for x in e] == [
        "Diagnostic manual", "Is a question a title?", "Two authors vs. one", "Lists without numbers: A reader\u2019s guide", "Undated work",
    ]  # fmt: skip
    assert all(x.title_sure for x in e) and [x.year for x in e] == [2013, 2012, 1999, 2010, None]
    assert e[0].ids == {"doi": "10.1176/appi.books.9780890425596"} and e[0].authors == ["American Psychiatric Association"]
    assert e[3].authors == ["Smith, J. A", "Jones, B"]


@pytest.mark.parametrize(
    "raw, title",
    [
        ("Aaron T Beck, Robert A Steer, and 1 others. 1996. Beck depression inventory. Psychological assessment.", "Beck depression inventory"),
        ("Pei-Wei Chen and Edward A. Lee. Polyver: A new approach. arXiv preprint arXiv:2605.26494, 2026.", "Polyver: A new approach"),
        ("Zhuo, S., Biddle, R. & Russello, G. SoK: Human-centered phishing. ACM Trans. 26, 1\u201327 (2023).", "SoK: Human-centered phishing"),
        ("K. Appel and W. Haken, Every planar map is four colorable. Illinois J. Math. 21, 429 (1977).", "Every planar map is four colorable"),
        ("Bondy, J. A. (2008). Graph theory [Doctoral dissertation, Waterloo]. ProQuest.", "Graph theory"),
        (r"\begin{APACrefauthors}Smith, J.\BCBT {}\ \BBA {} Lee, K.\end{APACrefauthors}\newblock \APACrefYearMonthDay{2010}{}{}. \newblock "
         r"{\BBOQ}\APACrefatitle {A fine title} {A fine title}.{\BBCQ} \newblock \APACjournalVolNumPages{Journal}{1}{2}{3--4}.", "A fine title"),
    ],
)  # fmt: skip
def test_author_first_styles(raw, title):
    e = bib.parse_entry("k", raw)
    assert e.title_sure and e.title == title and e.authors


@pytest.mark.parametrize("raw", ["N. Aslam and H. Zhou, Nature Reviews Physics 5, 157 (2023).", "IBM. Cost report 2025."])
def test_no_title_is_not_invented(raw):
    assert not bib.parse_entry("k", raw).title_sure


def test_citing_sentences_in_a_pdf():
    entries = bib.split_reference_text(APA)
    found = pdf._citations([latex.Section(2, "p. 1", "Page 1", APA)], entries)
    assert {(c.key, c.context) for c in found} == {
        ("4", "as shown by Smith and Jones (2010)."),
        ("2", "Others disagree (Beta et al., 2012)."),
    }


def test_names():
    assert citing.name("Wim van Dam") == {"given": "Wim", "family": "van Dam"}
    assert citing.name("Dam, Wim") == {"family": "Dam", "given": "Wim"}
    assert citing.name("John Smith Jr.") == {"given": "John", "family": "Smith", "suffix": "Jr."}
    assert citing.name("OpenAI") == {"literal": "OpenAI"}


def test_apa_output(lib, first):
    lattice = lib.add("10.1000/lat")["paper_id"]
    out = lib.cite([first["paper_id"], lattice], None, "APA")["references"]
    assert out[0]["reference"] == (
        "Example, D., & Test, E. (2021). *Circuit Bounds for Everyone* (arXiv:2101.00001). arXiv. https://doi.org/10.48550/arXiv.2101.00001"
    )
    assert out[1]["reference"] == "Lattice, G. (2020). Published work on lattices. *Journal of Tests*, *7*(2), 11\u201319. https://doi.org/10.1000/lat"
    assert [o["in_text"] for o in out] == ["(Example & Test, 2021)", "(Lattice, 2020)"] and "check" not in out[1]
    stub = refs(lib, first["paper_id"])["KL80"]["paper"]["paper_id"]
    assert "reference list" in lib.cite([stub], None, "apa")["references"][0]["check"][0]
    assert "volume = {7}" in lib.bibtex([lattice], None) and "pages = {11--19}" in lib.bibtex([lattice], None)
    for style in ("chicago", "mla", "harvard", "ieee"):
        assert "Lattice" in lib.cite([lattice], None, style)["references"][0]["reference"]
    with pytest.raises(LibraryError, match="no citation style"):
        lib.cite([lattice], None, "nonsense")


def test_odd_characters_in_titles():
    item = {"id": "1", "type": "book", "title": "If p<0.05 & x>1", "author": [citing.name("Ann Lee")]}
    assert "If p<0.05 & x>1" in citing.render([item], "apa")[0]["reference"]


def test_year_of_the_printed_issue_and_preprint_server():
    dates = {"issued": {"date-parts": [[2020, 6]]}, "published-print": {"date-parts": [[2021, 1]]}}
    assert _csl({"type": "journal-article", **dates})["year"] == "2021"
    assert _csl({"type": "posted-content", "publisher": "Center for Open Science", "group-title": "PsyArXiv"})["publisher"] == "PsyArXiv"


def test_question_mark_ends_the_title():
    item = {"id": "1", "type": "article-journal", "title": "Does it work?", "container-title": "J", "author": [citing.name("Ann Lee")]}
    assert "Does it work? *J*" in citing.render([item], "apa")[0]["reference"]


def test_reread_keeps_decisions(lib, first, monkeypatch):
    pid = first["paper_id"]
    vague = refs(lib, pid)["Vague"]["ref_id"]
    lib.resolve(vague, "ignore", "not a paper", "user")
    before = refs(lib, pid)
    # Now it is understood differently, as after an update.
    real = bib.parse_entry

    def better(key, raw):
        e = real(key, raw)
        if key == "Vague":
            e.title, e.title_sure = "Personal communication", True
        return e

    monkeypatch.setattr(bib, "parse_entry", better)
    lib.reread(pid)
    after = refs(lib, pid)
    assert after["Vague"]["status"] == "ignored" and {k: v["ref_id"] for k, v in after.items()} == {k: v["ref_id"] for k, v in before.items()}
    assert len(lib.search('"hierarchy collapses"', None, None, 5)["hits"]) == 1


def test_library_from_version_1(lib, first, tmp_path):
    file = tmp_path / "state" / "library.sqlite3"
    with sqlite3.connect(file) as db:
        db.execute("ALTER TABLE papers DROP COLUMN csl")
        db.execute("PRAGMA user_version = 1")
    db.close()
    again = Library(tmp_path / "state", tmp_path / "library", lib.sources)
    assert again.cite([first["paper_id"]], None, "apa")["references"]
    assert json.loads(sqlite3.connect(file).execute("SELECT csl FROM papers").fetchone()[0]) is not None
