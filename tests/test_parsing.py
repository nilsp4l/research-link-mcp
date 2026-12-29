import time

import pytest

from research_link import bib, latex, text


@pytest.mark.parametrize(
    "raw, ids",
    [
        ("arXiv:2212.09835v4 [math.CO]", {"arxiv": "2212.09835"}),
        ("CoRR, abs/1409.0473, 2014", {"arxiv": "1409.0473"}),
        ("arXiv:math.DG/0211065.", {"arxiv": "math/0211065"}),
        ("https://doi.org/10.1016/0022-0000(88)90010-4.", {"doi": "10.1016/0022-0000(88)90010-4"}),
        (r"doi:10.1007/978-3\_1", {"doi": "10.1007/978-3_1"}),
        ("10.48550/arXiv.1706.03762", {"arxiv": "1706.03762"}),
        ("pages 1234.56789 of vol. 3", {}),
    ],
)
def test_identifiers(raw, ids):
    assert text.identifiers(raw) == ids


@pytest.mark.parametrize(
    "raw, title, sure, year, first",
    [
        (r"L. Babai, ``Graph isomorphism,'' in \emph{STOC}, 2016.", "Graph isomorphism", True, 2016, "babai"),
        (r"G. D. Birkhoff and D. C. Lewis, \emph{Chromatic Polynomials}, Trans. {\bf 60} (1946), 355-451.", "Chromatic Polynomials", True, 1946, "birkhoff"),
        (
            r"{\sc Paul Erd\H{o}s, Leo Moser:} On a problem of tournaments. {\em Canad. Math. Bull.} 7 (1964)",
            "On a problem of tournaments",
            True,
            1964,
            "erdos",
        ),
        (r"A. Author. \newblock {\em Graph Theory}. \newblock Springer, 2008.", "Graph Theory", True, 2008, "author"),
        (r"\bibinfo{author}{\bibfnamefont{A.}~\bibnamefont{Einstein}}, \bibinfo{title}{On things} (\bibinfo{year}{1905})", "On things", True, 1905, "einstein"),
        (r"C. Vague, personal communication, 1999.", None, False, 1999, None),
    ],
)
def test_reference_styles(raw, title, sure, year, first):
    e = bib.parse_entry("k", raw)
    assert (e.title_sure, e.year) == (sure, year)
    if sure:
        assert e.title == title and text.surname(e.authors[0]) == first


def test_journal_in_italics_is_not_the_title():
    e = bib.parse_entry("k", r"A. Author, Some long result about many graphs, \emph{J. Comb. Theory} 12 (1990), 1--5.")
    assert e.title != "J. Comb. Theory" or not e.title_sure


def test_biblatex_bibtex_amsrefs():
    [e] = bib.parse_biblatex(
        r"\entry{k}{article}{}\name{author}{2}{}{{{hash=1}{family={G\"odel},familyi={G\bibinitperiod},given={Kurt},giveni={K\bibinitperiod}}}"
        r"{{hash=2}{family={Dam},given={Wim}}}}\field{title}{On things}\field{year}{1931}\verb{doi}" + "\n\\verb 10.1/x\n" + r"\endverb\endentry"
    )
    assert (e.title, e.authors, e.year) == ("On things", ["Gödel, Kurt", "Dam, Wim"], 1931)
    entries = bib.parse_bibtex('@string{j="J. ACM"} @article{a, title="On {F}oo" # " bar", author={A. B and C. D and others}, journal=j, year=2000}', {"a"})
    assert (entries[0].title, entries[0].authors, entries[0].venue) == ("On Foo bar", ["B, A.", "D, C."], "J. ACM")
    [e] = bib.parse_amsrefs(r"\bib{BL}{article}{author={Birkhoff, G.}, author={Lewis, D.}, title={Polynomials}, date={1946}}")
    assert (e.authors, e.year) == (["Birkhoff, G.", "Lewis, D."], 1946)


def test_reference_list_as_text():
    s = "Text [1] here.\nReferences\n[1] A. Bee. A title.\nMore, 1999.\n[2] C. Dee, “An-\nother title,” 2001.\n"
    entries = bib.split_reference_text(s)
    assert [e.key for e in entries] == ["1", "2"] and "More, 1999" in entries[0].raw and entries[1].title_sure
    numbered = "References\n1. A. Bee, One, 1999.\n2. C. Dee, Two, volume\n12. Springer, 2001.\n3. E. Eff, Three.\n"
    assert len(bib.split_reference_text(numbered)) == 3
    assert bib.split_reference_text("no list") == []


def test_source_that_is_odd():
    with pytest.raises(ValueError):
        latex.unpack(b"\x1f\x8bbroken")
    with pytest.raises(ValueError):
        latex.parse({"figure.bib": ""})
    loop = {"main.tex": r"\documentclass{a}\begin{document}\input{b}\end{document}", "b.tex": r"x \input{main} \input{b} \input{gone}"}
    assert "gone" in latex.parse(loop).warnings[0]
    assert latex.strip_comments("50\\% yes % no\n% gone\nlast") == "50\\% yes \nlast"


def test_long_odd_input_stays_fast():
    start = time.perf_counter()
    for raw in ("A. Name, " * 400, "Aa " * 3000, "``" + "x " * 3000, "{" * 2000, "\\emph{" * 500, "[" * 3000, "1. " * 2000):
        bib.parse_entry("k", raw)
        text.plain(raw)
        bib.split_reference_text("References\n" + raw)
        latex.parse({"m.tex": r"\documentclass{a}\begin{document}" + raw})
    assert time.perf_counter() - start < 10
