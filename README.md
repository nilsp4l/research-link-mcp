# research-link-mcp

A personal library of research papers for Claude. It keeps the full text of papers, what they cite, and your notes, and Claude can search and read all of it.

- Papers from arXiv are read from their LaTeX source, so formulas stay exact. Other papers can be added as PDF.
- References are settled in the library itself. Clear ones automatically, the rest is decided by you or Claude, is written down with a reason, and can be undone.
- Everything stays on your computer. No account and no API key is needed.

Contents: [Linux](#set-up-on-linux) · [Windows](#set-up-on-windows) · [Commands](#commands) · [MCP tools](#mcp-tools) · [What you can ask](#what-you-can-ask) · [Where things are](#where-things-are) · [What leaves the computer](#what-leaves-the-computer) · [Development](#development)

## Set up on Linux

You need [Podman](https://podman.io) (rootless), git and [Claude Code](https://code.claude.com/docs/en/quickstart).

```
git clone https://github.com/nilsp4l/research-link-mcp.git
cd research-link-mcp
scripts/linux/container.sh setup
claude
```

Allow `research-link` when Claude asks, then type `/library`.

`scripts/linux/container.sh` is the one script for the container:

| Command | Does |
|---|---|
| `setup [folder]` | builds and starts the library. `folder` is for PDFs and backups, `~/Research Library` if you name none. It is remembered |
| `start`, `stop`, `restart` | starts and stops it |
| `status`, `logs` | shows whether it runs, and its last messages |
| `backup` | saves a copy of the database into the `backups` folder |
| `update` | makes a backup and installs the newest version. The library is kept |

- **Start with the computer:** with systemd `systemctl --user enable podman-restart.service && loginctl enable-linger`. Otherwise let your session run `container.sh start`.
- **Use it in every folder**, not only in this one: `claude mcp add --transport http --scope user research-link http://localhost:8765/mcp`

## Set up on Windows

You need the [Claude app](https://claude.com/download) with a paid plan. No terminal is needed.

1. Download this project: **Code > Download ZIP** at the top of its GitHub page. Unpack it into a folder that stays, such as `Documents\research-link-mcp`.
2. Open the Claude app and go to the **Code** tab. In the folder menu under the text field choose **Open a folder**, and select the unpacked folder. Confirm that you trust it, and allow `research-link` if it asks.
3. Type `/library-setup`. Claude installs what is missing, explains every step, and adds a first paper with you.

### Code tab or Chat tab?

| | Code tab | Chat tab |
|---|---|---|
| Add, search and read papers, go from one paper to the next, notes, citations | yes | yes, once it is connected |
| The commands below | yes, with the project folder open | no |

`/library-setup` offers to connect the Chat tab. After that, quit the app completely, also its icon next to the clock, and open it again.

<details>
<summary>Windows without the commands</summary>

```
powershell -ExecutionPolicy Bypass -File scripts\windows\install.ps1
powershell -ExecutionPolicy Bypass -File scripts\windows\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\windows\connect-chat.ps1
```

- `install.ps1` installs WSL and Podman. Restart if it says so.
- `setup.ps1` builds and starts the library. It takes `-Library "<folder>"`, `-Lookups off` and `-Autostart off`, and remembers them. Run it again to update.
- `connect-chat.ps1` connects the Chat tab. It adds one entry to `claude_desktop_config.json` and keeps a copy of the old file.

</details>

## Commands

Shortcuts for Claude Code, on top of the tools below. Type them in Claude Code, with this folder open. In the Claude app that is the Code tab.

| Command | Does | Linux | Windows |
|---|---|---|---|
| `/library` | shows what is in the library, what waits to be done, and what you can ask | yes | yes |
| `/library-references` | goes through unclear references: settles the obvious ones, asks you about the rest. `/library-references <paper title>` for one paper | yes | yes |
| `/library-setup` | installs and starts everything, continues after a restart, connects the Chat tab | uses `container.sh` | yes |
| `/library-update` | makes a backup and installs the newest version | uses `container.sh` | yes |
| `/library-fix` | finds out why something does not work and repairs it. Never deletes the library | yes | yes |

You never have to know them: asking "is something wrong with my library?" works too.

## MCP tools

What the server offers to Claude, or to any other MCP client. Claude picks them by itself, you only ask. Parameters with `?` are optional.

**Add**

| Tool | Does |
|---|---|
| `add_paper(identifier)` | adds a paper by arXiv ID, DOI or link, with its text and references. A DOI needs a version on arXiv, otherwise only the details are added |
| `add_pdf(filename, title?, authors?, year?, identifier?, paper_id?)` | adds a PDF from the `inbox` folder |
| `expand_references(paper_id, limit?)` | downloads the papers that a paper cites, in the background, as far as arXiv has them |
| `reread_paper(paper_id)` | reads the kept file again, useful after an update. Decisions, notes and tags are kept |
| `search_arxiv(query, limit?)` | finds papers on arXiv that are not in the library yet |

**Search and read**

| Tool | Does |
|---|---|
| `search_library(query, paper_id?, tag?, limit?)` | searches text, titles, abstracts, authors and notes by keyword or "exact phrase" |
| `list_papers(tag?, only_with_text?, limit?, offset?)` | lists the papers, newest first |
| `get_paper(paper_id)` | abstract, versions, table of contents, notes and tags of a paper |
| `get_section(paper_id, section, start?, max_characters?, document_id?)` | the original text of a section, with exact LaTeX if it came from arXiv |
| `library_status()` | number of papers, open questions, downloads, and PDFs that wait in the inbox |

**Follow citations**

| Tool | Does |
|---|---|
| `get_references(paper_id)` | what a paper cites |
| `get_cited_by(paper_id)` | which papers in the library cite it, with the sentences |
| `get_cited_by_outside(paper_id, limit?)` | who cites it outside the library, from OpenCitations. Needs a DOI |
| `find_citation_path(from_paper_id, to_paper_id)` | the shortest chain of citations between two papers |
| `list_most_cited_missing(limit?)` | papers that the library cites most but has no text of |

**Settle unclear references**

| Tool | Does |
|---|---|
| `list_unresolved_references(paper_id?, limit?, offset?, suggest?)` | unclear entries with the citing sentence and candidates. `suggest` also asks Crossref and zbMATH |
| `resolve_references(decisions)` | records what entries mean: a known paper, a new one, or none. Also corrects wrong matches |
| `merge_papers(keep_paper_id, drop_paper_id, reason, decided_by)` | joins two records of the same work, both texts stay |
| `list_decisions(limit?)` | past decisions, with who made them and why |
| `undo_decision(decision_id)` | takes a decision back |

**Write and organise**

| Tool | Does |
|---|---|
| `format_citations(paper_ids?, tag?, style?)` | reference list and in-text citations in APA 7, Chicago, MLA, Harvard, IEEE and other styles |
| `export_bibtex(paper_ids?, tag?)` | the same as BibTeX |
| `add_note(paper_id, text)` | attaches a note to a paper |
| `delete_note(note_id)` | deletes a note |
| `tag_paper(paper_id, add?, remove?)` | adds or removes tags |
| `remove_paper(paper_id)` | removes a paper's text, and also its notes and tags unless another paper in the library cites it. Files in the folder stay |
| `backup_library()` | saves a copy of the database into the `backups` folder |

## What you can ask

Everything else is plain questions, for example:

- "Add arXiv 1907.00847 to my library, and the papers it cites."
- "Which of my papers use Cauchy's interlace theorem? Show me the exact statement."
- "Read the proof in section 2, then look up the paper it takes the lemma from and check that it says that."
- "How are these two papers connected? Who cites this one?"
- "What do my papers cite often that I don't have yet?"
- "Add the PDF in my inbox."
- "Give me the reference list for these papers in APA." Chicago, MLA, Harvard, IEEE and others work too, and BibTeX.

## Where things are

The library folder is `Research Library`, in your documents on Windows and in your home folder on Linux, unless you chose another one.

| What | Where in it |
|---|---|
| PDFs you want to add | `inbox` |
| Downloaded sources and PDFs | `papers` |
| Backups ("back up my library") | `backups` |
| The database | not in the folder, but in the Podman volume `research-link-data` |

**Never delete the volume `research-link-data`** without a backup, it holds the library. To restore a backup:

```
podman stop research-link-mcp
podman run --rm -v research-link-data:/data -v "<your library folder>:/library" localhost/research-link-mcp sh -c "rm -f /data/library.sqlite3-*; cp /library/backups/<file> /data/library.sqlite3"
podman start research-link-mcp
```

## What leaves the computer

Only lookups: arXiv sees which papers are downloaded and searched, and the IDs of cited papers. Crossref, zbMATH and OpenCitations see the DOIs, titles and references that are looked up. Notes and whole PDFs are never sent. For a PDF without an ID, Crossref also gets the first lines of page one to recognise it. Everything except arXiv is switched off with `setup.ps1 -Lookups off` on Windows and `LOOKUPS=off scripts/linux/container.sh setup` on Linux.

What Claude reads from the library is sent to Claude, as in any conversation.

## Development

```
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/pytest
tests/container.sh      # tests the container with throwaway data, needs Podman
```

| File | Does |
|---|---|
| `latex.py`, `pdf.py`, `bib.py`, `text.py` | read papers and bibliographies, on top of pylatexenc, pybtex and PDFium |
| `matching.py` | decides which paper a reference means, or that it is unclear |
| `library.py`, `db.py` | the library and its SQLite database |
| `citing.py` | reference lists in APA and other styles, on top of citeproc-py |
| `sources.py` | arXiv, Crossref, zbMATH, OpenCitations |
| `server.py` | the MCP tools |
| `scripts`, `.claude/skills` | setup, and the commands that explain it |

## License

MIT, see `LICENSE`. The citation styles come from the [CSL project](https://citationstyles.org) (CC BY-SA 3.0) and are installed as a package.
