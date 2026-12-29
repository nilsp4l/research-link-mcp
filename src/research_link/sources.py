"""Outside services, none needs a key. arXiv provides papers, the others only look up and suggest."""

from __future__ import annotations

import fcntl
import html
import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from pathlib import Path

import httpx

from . import __version__, text

ATOM = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom", "o": "http://a9.com/-/spec/opensearch/1.1/"}
MAX_DOWNLOAD = 100 * 1024 * 1024


class SourceError(Exception):
    """An outside service failed or does not know the paper. The message is meant for the user."""


class NotFound(SourceError):
    pass


@dataclass
class Meta:
    title: str
    authors: list[str] = field(default_factory=list)
    year: int | None = None
    venue: str | None = None
    abstract: str | None = None
    ids: dict[str, str] = field(default_factory=dict)
    version: str | None = None
    csl: dict[str, str] = field(default_factory=dict)  # volume, pages and so on, for citations


_CSL_TYPES = {
    "journal-article": "article-journal", "proceedings-article": "paper-conference", "book": "book", "monograph": "book",
    "edited-book": "book", "reference-book": "book", "book-chapter": "chapter", "dissertation": "thesis", "report": "report",
    "posted-content": "article", "dataset": "dataset",
}  # fmt: skip


def _year(item: dict) -> int | None:
    """The year of the printed issue, which citations use. 'issued' is the earliest date, often the one online."""
    for date in ((item.get("journal-issue") or {}).get("published-print"), item.get("published-print"), item.get("issued")):
        parts = ((date or {}).get("date-parts") or [[None]])[0]
        if parts and parts[0]:
            return parts[0]
    return None


def _csl(item: dict) -> dict[str, str]:
    """What citation styles need beyond title, authors and year, in the names of CSL."""
    out = {"type": _CSL_TYPES.get(item.get("type", ""), "article-journal" if item.get("container-title") else "document")}
    if year := _year(item):
        out["year"] = str(year)
    if venue := " ".join(item.get("container-title") or []):
        out["container-title"] = html.unescape(venue)
    for key in ("volume", "issue", "page", "publisher", "edition-number", "article-number"):
        if isinstance(item.get(key), str):
            out[{"edition-number": "edition", "article-number": "number"}.get(key, key)] = item[key]
    if out["type"] in ("article-journal", "paper-conference"):
        out.pop("publisher", None) if out["type"] == "article-journal" else None
    if out["type"] == "article":  # a preprint: its server, not the company behind it
        server = item.get("group-title") or next((i.get("name") for i in item.get("institution") or [] if i.get("name")), None)
        out |= {"publisher": server} if server else {}
    if subtitle := " ".join(item.get("subtitle") or []):
        out["subtitle"] = text.plain(re.sub(r"<[^>]+>", "", subtitle))
    return out


class Sources:
    def __init__(self, state_dir: Path, lookups: bool = True, transport: httpx.BaseTransport | None = None):
        self.lookups = lookups
        self._state = state_dir
        self._http = httpx.Client(
            timeout=60,
            follow_redirects=True,
            transport=transport,
            headers={"User-Agent": f"research-link-mcp/{__version__}"},
        )

    def _wait(self, host: str, seconds: float) -> None:
        """Keep requests to a host apart, also across processes (HTTP server and stdio sessions)."""
        path = self._state / f".last-{host}"
        with open(path, "a+") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.seek(0)
            last = float(f.read() or 0)
            time.sleep(min(seconds, max(0.0, last + seconds - time.time())))
            f.seek(0)
            f.truncate()
            f.write(str(time.time()))

    def _get(self, host: str, gap: float, url: str, **params: object) -> bytes:
        for attempt in range(3):
            self._wait(host, gap)
            try:
                with self._http.stream("GET", url, params=params or None) as r:
                    if r.status_code in (429, 500, 502, 503, 504) and attempt < 2:
                        retry = r.headers.get("retry-after", "")
                        time.sleep(min(30, int(retry) if retry.isdigit() else 5 * (attempt + 1)))
                        continue
                    if r.status_code == 404:
                        raise NotFound(f"{host} does not have this paper")
                    if r.status_code >= 400:
                        raise SourceError(f"{host} answered with HTTP {r.status_code}")
                    data = bytearray()
                    for part in r.iter_bytes():
                        data += part
                        if len(data) > MAX_DOWNLOAD:
                            raise SourceError(f"the file from {host} is larger than {MAX_DOWNLOAD // 2**20} MB")
                    return bytes(data)
            except httpx.HTTPError as e:
                if attempt == 2:
                    raise SourceError(f"{host} cannot be reached: {type(e).__name__}") from e
        raise SourceError(f"{host} is busy, try again later")

    # --- arXiv: one connection, 3 seconds apart, as its terms ask ---

    def _arxiv_query(self, **params: object) -> list[Meta]:
        data = self._get("arxiv", 3, "https://export.arxiv.org/api/query", **params)
        try:
            feed = ET.fromstring(data)
        except ET.ParseError as e:
            raise SourceError("arxiv sent an unreadable answer") from e
        out = []
        for entry in feed.findall("a:entry", ATOM):
            m = re.search(r"/abs/(.+?)(v\d+)?$", entry.findtext("a:id", "", ATOM))
            title = text.plain(entry.findtext("a:title", "", ATOM))
            if not m or not title:
                continue
            ids = {"arxiv": m[1]}
            if doi := entry.findtext("x:doi", None, ATOM):
                ids["doi"] = doi.strip().lower()
            out.append(
                Meta(
                    title=title,
                    authors=[a.findtext("a:name", "", ATOM).strip() for a in entry.findall("a:author", ATOM)],
                    year=int(entry.findtext("a:published", "0", ATOM)[:4]) or None,
                    venue=entry.findtext("x:journal_ref", None, ATOM),
                    abstract=" ".join(entry.findtext("a:summary", "", ATOM).split()) or None,
                    ids=ids,
                    version=m[2],
                )
            )
        return out

    def arxiv_many(self, ids: list[str]) -> dict[str, Meta]:
        found = {}
        for i in range(0, len(ids), 50):
            part = ids[i : i + 50]
            for meta in self._arxiv_query(id_list=",".join(part), max_results=len(part)):
                found[meta.ids["arxiv"]] = meta
        return found

    def arxiv_search(self, query: str, limit: int = 10) -> list[Meta]:
        words = re.findall(r"\w+", text.fold(query))
        if not words:
            return []
        return self._arxiv_query(search_query=" AND ".join(f"all:{w}" for w in words[:12]), max_results=limit)

    def arxiv_by_title(self, title: str) -> list[Meta]:
        words = re.findall(r"\w+", text.fold(title))
        return self._arxiv_query(search_query='ti:"' + " ".join(words[:20]) + '"', max_results=5) if words else []

    def arxiv_source(self, arxiv_id: str, version: str | None) -> bytes:
        return self._get("arxiv", 3, f"https://export.arxiv.org/e-print/{arxiv_id}{version or ''}")

    def arxiv_pdf(self, arxiv_id: str, version: str | None) -> bytes:
        return self._get("arxiv", 3, f"https://export.arxiv.org/pdf/{arxiv_id}{version or ''}")

    # --- Crossref ---

    @staticmethod
    def _crossref_meta(item: dict) -> Meta | None:
        title = " ".join(item.get("title") or [])
        if not title or not item.get("DOI"):
            return None
        names = [", ".join(p for p in (a.get("family"), a.get("given")) if p) or a.get("name", "") for a in item.get("author") or []]
        return Meta(
            title=text.plain(re.sub(r"<[^>]+>", "", title)),
            authors=[n for n in names if n],
            year=_year(item),
            venue=" ".join(item.get("container-title") or []) or None,
            ids={"doi": item["DOI"].lower()},
            csl=_csl(item),
        )

    def _crossref(self, **params: object) -> list[Meta]:
        if not self.lookups:
            return []
        data = self._get("crossref", 1, "https://api.crossref.org/works", **params)
        try:
            items = json.loads(data)["message"]["items"]
        except (ValueError, KeyError, TypeError) as e:
            raise SourceError("crossref sent an unreadable answer") from e
        return [m for m in map(self._crossref_meta, items) if m]

    def crossref_many(self, dois: list[str]) -> dict[str, Meta]:
        found = {}
        dois = [d for d in dois if "," not in d]
        for i in range(0, len(dois), 40):
            part = dois[i : i + 40]
            for meta in self._crossref(filter=",".join(f"doi:{d}" for d in part), rows=len(part)):
                found[meta.ids["doi"]] = meta
        return found

    def crossref_suggest(self, reference: str, limit: int = 3) -> list[Meta]:
        return self._crossref(**{"query.bibliographic": reference[:400], "rows": limit})

    # --- zbMATH and OpenCitations ---

    def _json(self, host: str, url: str, **params: object) -> object:
        try:
            return json.loads(self._get(host, 1, url, **params))
        except ValueError as e:
            raise SourceError(f"{host} sent an unreadable answer") from e

    def zbmath_suggest(self, title: str, limit: int = 3) -> list[Meta]:
        """Mathematics, including papers that are too old for a DOI."""
        words = re.findall(r"\w+", text.fold(title))[:15]
        if not self.lookups or len(words) < 2:
            return []
        url = "https://api.zbmath.org/v1/document/_search"
        try:
            data = self._json("zbmath", url, search_string="ti:(" + " ".join(words) + ")", page=0, results_per_page=limit)
        except NotFound:  # its way to say that nothing matches
            return []
        out = []
        for item in (data.get("result") if isinstance(data, dict) else None) or []:
            name = (item.get("title") or {}).get("title")
            if not name:
                continue
            year = str(item.get("year") or "")
            ids = next((text.identifiers(x["identifier"]) for x in item.get("links") or [] if x.get("type") == "doi"), {})
            authors = [a["name"] for a in (item.get("contributors") or {}).get("authors") or [] if a.get("name")]
            venue = (item.get("source") or {}).get("source")
            out.append(Meta(text.plain(name), authors, int(year) if year.isdigit() else None, venue, ids=ids))
        return out

    def citing_dois(self, doi: str) -> list[tuple[str, str]]:
        """DOIs of papers that cite this one, with their date."""
        if not self.lookups:
            raise SourceError("outside lookups are switched off")
        data = self._json("opencitations", f"https://api.opencitations.net/index/v2/citations/doi:{doi}")
        out = []
        for item in data if isinstance(data, list) else []:
            found = re.search(r"doi:(\S+)", item.get("citing", ""))
            if found:
                out.append((found[1].lower(), item.get("creation") or ""))
        return out
