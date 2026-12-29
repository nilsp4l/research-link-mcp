---
name: library-update
description: Installs the newest version of the research library program. Makes a backup first and keeps the library. Use when the user asks for an update or a newer version.
allowed-tools: Bash(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1), PowerShell(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1)
---

# Update the research library

For Windows. On Linux: make a backup with `backup_library`, then `git pull --ff-only` and `scripts/linux/setup.sh`, and continue at step 4.

The user may not be technical. Plain words, short, in their language, no raw output.

1. Run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1`. If `next` is `start`, run `scripts/windows/start.ps1` the same way. If the library still does not answer, follow `.claude/skills/library-fix/SKILL.md` first.
2. Say that a backup is made first, that it takes a few minutes, and that the library cannot be used meanwhile. Then run `scripts/windows/update.ps1` and give it 10 minutes.
3. It failed: the library is safe. Run the check again and follow `.claude/skills/library-fix/SKILL.md`.
4. It worked: compare `running_version` before and after, call `library_status`, and say that everything is there.
5. The version changed: the program may read papers better now. Look for papers that have few or no references although they should have some. Offer to read them again with `reread_paper`, one after the other. Decisions, notes and tags are kept.
6. Ask them to close and open Claude Code once, so that new functions show up.
