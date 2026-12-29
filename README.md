# research-link-mcp

A personal library of research papers for Claude. It keeps the full text of papers, what they cite, and your notes, and Claude can search and read all of it.

- Papers from arXiv are read from their LaTeX source, so formulas stay exact. Other papers can be added as PDF.
- References are settled in the library itself. Clear ones automatically, the rest is decided by you or Claude, is written down with a reason, and can be undone.
- Everything stays on your computer. No account and no API key is needed.

## Set up on Windows

You need [Claude Code](https://code.claude.com/docs/en/desktop-quickstart), as the desktop app or in the terminal, with a paid Claude plan.

1. Download this project: **Code > Download ZIP** at the top of its GitHub page. Unpack it into a folder that stays, such as `Documents\research-link-mcp`.
2. Open that folder in Claude Code. Confirm that you trust it, and allow `research-link` if it asks.
3. Type `/library-setup`. Claude installs what is missing and explains every step.

| Command | Does |
|---|---|
| `/library` | shows what is in the library and what you can ask |
| `/library-setup` | sets it up, and continues after a restart |
| `/library-references` | goes through unclear references with you |
| `/library-update` | gets the newest version, after a backup |
| `/library-fix` | finds out why something does not work |

<details>
<summary>Without the commands</summary>

```
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1
```

Restart in between if `install.ps1` says so. `setup.ps1` takes `-Library "<folder>"`, `-Lookups off` and `-Autostart off`, and remembers them. Run it again to update.

To use the library in every folder, not only in this one: `claude mcp add --transport http --scope user research-link http://localhost:8765/mcp`

For Claude Desktop without Claude Code, add this to `%APPDATA%\Claude\claude_desktop_config.json` and restart it:

```json
{"mcpServers": {"research-link": {"command": "podman", "args": ["exec", "-i", "research-link-mcp", "research-link", "stdio"]}}}
```

</details>

## Use it

Just ask Claude, for example:

- "Add arXiv 1907.00847 to my library, and the papers it cites."
- "Which of my papers use Cauchy's interlace theorem? Show me the exact statement."
- "Go through the unclear references with me."
- "What do my papers cite often that I don't have yet?"
- "Add the PDF in my inbox."
- "Give me the reference list for these papers in APA." Chicago, MLA, Harvard, IEEE and others work too, and BibTeX.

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

Only lookups: arXiv sees which papers are downloaded and searched, and the IDs of cited papers. Crossref, zbMATH and OpenCitations see the DOIs, titles and references that are looked up. Notes and whole PDFs are never sent. For a PDF without an ID, Crossref also gets the first lines of page one to recognise it. Everything except arXiv is switched off with `setup.ps1 -Lookups off`.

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
| `citing.py` | reference lists in APA and other styles, on top of citeproc-py |
| `sources.py` | arXiv, Crossref, zbMATH, OpenCitations |
| `server.py` | the MCP tools |
| `scripts/windows`, `.claude/skills` | setup on Windows, and the commands that explain it |

## License

MIT, see `LICENSE`. The citation styles come from the [CSL project](https://citationstyles.org) (CC BY-SA 3.0) and are installed as a package.
