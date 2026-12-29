---
name: library
description: Start here. Shows what is in the research library, what can be done with it, and what to do next. Use when someone asks what this is, how it works, or what they can ask.
allowed-tools: Bash(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1), PowerShell(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1)
---

# The research library: overview

The user is a researcher and may not be technical. Write short, in plain words, in their language. No words like container, MCP, server or JSON.

1. Call `library_status` of research-link.
   - The tool is missing or fails: run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1`. If `next` is `ready`, the library runs but Claude is not connected to it yet: ask the user to close Claude Code, open it again in this folder, and allow "research-link" if asked. Otherwise offer `/library-setup` if it was never set up (`install`, `setup`, `restart`, `turn_on_virtualization`), or `/library-fix`.
2. Say in two or three sentences what is in the library.
3. If something waits, say so and offer to do it: PDFs in the inbox that are not added yet, unclear references, failed downloads.
4. Show about five things they can ask, with real titles or topics from their library. Pick what fits from: add a paper by link, DOI or PDF; find where something is said and show the exact passage; who cites a paper; which often cited papers are missing; a reference list in APA; notes; a backup.
5. Mention the other commands in one line each: `/library-references` (go through unclear references), `/library-update` (newest version), `/library-fix` (when something does not work).

If the user asked for something specific, do that instead: $ARGUMENTS
