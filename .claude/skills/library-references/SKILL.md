---
name: library-references
description: Goes through references where it is unclear which paper they mean, settles the obvious ones, and asks the user about the rest. Use when there are unresolved references, or before a reference list is exported.
argument-hint: "[paper title]"
---

# Go through unclear references

Paper, if only one is meant: $ARGUMENTS

1. Call `list_unresolved_references` with `suggest: true`, 10 at a time. If a paper is named above, find it with `search_library` first and pass its `paper_id`. Say how many there are.
2. Settle those that leave no doubt yourself with `resolve_references` and `decided_by: "claude"`:
   - `match`: title, authors and year of the entry fit a paper in the library. Small differences in spelling are fine, another year is only fine for a preprint and its published version.
   - `new`: the entry names a real work with title and authors, and none of the candidates in the library is that work. Pass title, authors and year as in the entry. Pass a DOI only if an outside candidate has the same title and authors.
   - `ignore`: it is not a work, such as a table note that was read as a reference, or a bare link to a website.
   Give the reason in one sentence. An ID that belongs to another paper is a mistake in the entry: decide by title and authors, not by the ID.
3. Ask the user about the rest, at most four at a time: the entry in readable form, the sentence that cites it, and the possible papers with authors and year. Always offer "I don't know". Record the answers with `decided_by: "user"`.
4. "I don't know" stays open. Never guess to get the list empty.
5. Continue with the next 10 after asking. At the end say how many you settled, how many the user settled, and how many are open. Mention that every decision can be taken back.
6. If `possible_duplicates` or the candidates show the same work twice in the library, ask before `merge_papers`.
