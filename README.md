# research-link-mcp

A personal library of research papers for Claude. It keeps the full text of papers, what they cite, and your notes, and Claude can search and read all of it.

- Papers from arXiv are read from their LaTeX source, so formulas stay exact. Other papers can be added as PDF.
- References are settled in the library itself. Clear ones automatically, the rest is decided by you or Claude, is written down with a reason, and can be undone.
- Everything stays on your computer. No account and no API key is needed.

## Set up on Windows

1. Download this project: on its GitHub page **Code > Download ZIP**, then unpack it to a folder that stays, such as `Documents\research-link-mcp`. The library starts from there with Windows.
2. Install Podman: `winget install -e --id RedHat.Podman`, then restart the computer.
3. In the project folder: `powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1`
4. Connect Claude Code: `claude mcp add --transport http --scope user research-link http://localhost:8765/mcp`

For Claude Desktop, add this to `%APPDATA%\Claude\claude_desktop_config.json` and restart it:

```json
{"mcpServers": {"research-link": {"command": "podman", "args": ["exec", "-i", "research-link-mcp", "research-link", "stdio"]}}}
```

Run `setup.ps1` again to update. The library is kept.

## Use it

Just ask Claude, for example:

- "Add arXiv 1907.00847 to my library, and the papers it cites."
- "Which of my papers use Cauchy's interlace theorem? Show me the exact statement."
- "Go through the unclear references with me."
- "What do my papers cite often that I don't have yet?"
- "Add the PDF in my inbox."

## Where things are

| What | Where |
|---|---|
| PDFs you want to add | `Documents\Research Library\inbox` |
| Downloaded sources and PDFs | `Documents\Research Library\papers` |
| Backups ("back up my library") | `Documents\Research Library\backups` |
| The database | Podman volume `research-link-data` |

**Never delete the volume `research-link-data`** without a backup, it holds the library. To restore a backup:

```
podman stop research-link-mcp
podman run --rm -v research-link-data:/data -v "<your library folder>:/library" localhost/research-link-mcp sh -c "rm -f /data/library.sqlite3-*; cp /library/backups/<file> /data/library.sqlite3"
podman start research-link-mcp
```

## What leaves the computer

Only lookups: arXiv sees which papers are downloaded and searched, and the IDs of cited papers. Crossref, zbMATH and OpenCitations see the DOIs, titles and references that are looked up. Notes and PDFs are never sent. Everything except arXiv is switched off with `-e RESEARCH_LOOKUPS=off` in `setup.ps1`.

What Claude reads from the library is sent to Claude, as in any conversation.

## Development

```
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
scripts/linux/test-container.sh      # needs Podman
```

| File | Does |
|---|---|
| `latex.py`, `pdf.py`, `bib.py`, `text.py` | read papers and bibliographies, on top of pylatexenc, pybtex and PDFium |
| `matching.py` | decides which paper a reference means, or that it is unclear |
| `library.py`, `db.py` | the library and its SQLite database |
| `sources.py` | arXiv, Crossref, zbMATH, OpenCitations |
| `server.py` | the MCP tools |

## License

MIT, see `LICENSE`.
