import io
import json
import tarfile
from urllib.parse import parse_qs, urlparse

import httpx
import pytest

from research_link.library import Library
from research_link.sources import Sources

MAIN = r"""\documentclass{article}
\newcommand{\SAT}{\mathsf{SAT}}
\newtheorem{theorem}{Theorem}
\title{Circuit Bounds for Everyone}
\begin{document}
\begin{abstract}We bound circuits. 50\% shorter. % \cite{hidden}
\end{abstract}
\section{Introduction}
Karp and Lipton \cite{KL80} studied advice. We follow \cite[Thm 2]{Good,Wrong} closely. See also \cite{Vague}.
\input{proof}
\appendix
\section{Extra}
Nothing on polynomials here.
\begin{thebibliography}{9}
\bibitem{KL80} R. Karp and R. Lipton. \newblock Some connections between nonuniform and uniform complexity classes. \newblock {\em STOC}, 1980.
\bibitem{Good} Anna Good. \newblock A good theorem about graphs. \newblock arXiv:2001.00002, 2020.
\bibitem{Wrong} Bert Wrong. \newblock Sorting with a wrong identifier. \newblock arXiv:2001.00003, 2020.
\bibitem{Vague} C. Vague, personal communication, 1999.
\end{thebibliography}
\end{document}
"""
PROOF = r"""\subsection{The proof}
\begin{theorem}\label{t}If $\SAT \in P/poly$ then the hierarchy collapses to Erd\H{o}s.\end{theorem}
"""
SECOND = r"""\documentclass{article}\begin{document}\section{Start}
As shown before \cite{x}. \cite{v}
\begin{thebibliography}{9}
\bibitem{x} Dora Example. \newblock Circuit bounds for everyone. \newblock Preprint, 2021.
\bibitem{v} C. Vague, personal communication, 1999.
\end{thebibliography}\end{document}"""


def tar(files):
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as t:
        for name, content in files.items():
            info = tarfile.TarInfo(name)
            info.size = len(content.encode())
            t.addfile(info, io.BytesIO(content.encode()))
    return buffer.getvalue()


ARXIV = {
    "2101.00001": ("Circuit Bounds for Everyone", ["Dora Example", "Emil Test"], 2021, tar({"main.tex": MAIN, "proof.tex": PROOF})),
    "2001.00002": ("A Good Theorem about Graphs", ["Anna Good"], 2020, tar({"a.tex": SECOND})),
    "2001.00003": ("Galaxies and dust in the early universe", ["Zoe Star"], 2020, b""),
    "2202.00004": ("A Second Paper", ["Finn Second"], 2022, tar({"b.tex": SECOND})),
    "1905.00005": ("Published Work on Lattices", ["Gita Lattice"], 2019, tar({"c.tex": SECOND})),
}
CROSSREF = {"10.1000/lat": ("Published work on lattices", "Lattice", 2020), "10.1000/closed": ("Only behind a paywall", "Closed", 2010)}


class Web:
    """Answers like the outside services, and counts what is asked."""

    def __init__(self):
        self.down = set()
        self.calls = []

    def feed(self, ids):
        out = "<feed xmlns='http://www.w3.org/2005/Atom'>"
        for i in ids:
            if i in ARXIV:
                title, authors, year, _ = ARXIV[i]
                people = "".join(f"<author><name>{a}</name></author>" for a in authors)
                out += f"<entry><id>http://arxiv.org/abs/{i}v1</id><title>{title}</title><published>{year}-01-01T00:00:00Z</published>"
                out += f"<summary>About {title}.</summary>{people}</entry>"
        return out + "</feed>"

    def __call__(self, request):
        url = urlparse(str(request.url))
        q = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.calls.append(str(request.url))
        if url.hostname in self.down:
            return httpx.Response(400)
        if url.path == "/api/query":
            if "id_list" in q:
                return httpx.Response(200, text=self.feed(q["id_list"].split(",")))
            words = q["search_query"].split('"')[1] if '"' in q["search_query"] else "?"
            return httpx.Response(200, text=self.feed([i for i, p in ARXIV.items() if p[0].lower() == words]))
        if url.path.startswith("/e-print/"):
            return httpx.Response(200, content=ARXIV[url.path.removeprefix("/e-print/").split("v")[0]][3])
        if url.hostname == "api.crossref.org":
            dois = [f.removeprefix("doi:") for f in q.get("filter", "").split(",")]
            items = [
                {
                    "DOI": d,
                    "title": [CROSSREF[d][0]],
                    "author": [{"family": CROSSREF[d][1], "given": "G."}],
                    "issued": {"date-parts": [[CROSSREF[d][2]]]},
                    "type": "journal-article",
                    "container-title": ["Journal of Tests"],
                    "volume": "7",
                    "issue": "2",
                    "page": "11-19",
                }
                for d in dois
                if d in CROSSREF
            ]
            return httpx.Response(200, text=json.dumps({"message": {"items": items}}))
        if url.hostname == "api.opencitations.net":
            return httpx.Response(200, text=json.dumps([{"citing": "omid:br/1 doi:10.1000/closed", "creation": "2021"}]))
        return httpx.Response(404)


@pytest.fixture
def web():
    return Web()


@pytest.fixture
def lib(tmp_path, web, monkeypatch):
    monkeypatch.setattr(Sources, "_wait", lambda *a: None)
    state = tmp_path / "state"
    state.mkdir()
    return Library(state, tmp_path / "library", Sources(state, transport=httpx.MockTransport(web)))


@pytest.fixture
def first(lib):
    return lib.add("https://arxiv.org/abs/2101.00001")


def refs(lib, paper_id):
    return {r["key"]: r for r in lib.references(paper_id)}
