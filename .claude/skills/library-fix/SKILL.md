---
name: library-fix
description: Finds out why the research library does not work and repairs it. Use when the library does not answer, tools of research-link are missing or fail, or the user says it is broken.
allowed-tools: Bash(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1), PowerShell(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1)
---

# Repair the research library

For Windows. On Linux use `podman ps -a`, `podman logs --tail 50 research-link-mcp` and `scripts/linux/setup.sh` instead of the scripts below, the rules are the same.

The user may not be technical. Say in plain words, in their language, what is wrong and what you do about it. Do not paste raw errors.

## Never
- Never delete the Podman volume `research-link-data`, never run `podman machine rm`, `podman machine reset`, `podman system reset` or `podman volume prune`: **the whole library is in there**. If nothing else seems to help, stop and say so.
- Never edit the program in `src` or the scripts to get around a problem.
- Change nothing else on the computer without asking.

## Steps

1. Run `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1`
2. Act on `next`. Run the scripts the same way as the check:
   - `ready`: the library runs. Tools are missing in Claude: ask the user to close Claude Code, open it again in this folder, and allow "research-link" if asked. Tools are there but one fails: read its message, it says what to do. An outside service can be down (arXiv, Crossref), then trying again later is enough.
   - `start`: run `scripts/windows/start.ps1`. It happens after a restart. If `starts_with_windows` is false, offer `scripts/windows/setup.ps1 -Autostart on`.
   - `install`, `setup`, `restart` or `turn_on_virtualization`: follow `.claude/skills/library-setup/SKILL.md`. If they had a library before, tell them that it is still there and will be back after this.
   - `broken`: look at `log` in the output, then `podman logs --tail 50 research-link-mcp`. Then try one after the other, and check after each:
     1. `podman restart research-link-mcp`
     2. `podman machine stop`, then `scripts/windows/start.ps1`. Ask first if they use Podman for something else.
     3. `scripts/windows/setup.ps1`, which builds the program again and keeps the library
   - The Chat tab of the Claude app does not see the library, and `next` is `ready`: run `scripts/windows/connect-chat.ps1`, then they quit the app completely, also its icon next to the clock, and open it again.
3. Another program uses port 8765 ("address already in use"): find out which one with `Get-NetTCPConnection -LocalPort 8765` and ask the user if it can be closed.
4. Something in the library is wrong or missing, and an older state is wanted: backups are in the `backups` folder of the library. "Where things are" in `README.md` says how to restore one. It replaces the library as it is now, so make a backup of that first, and ask.
5. Check that it works: call `library_status` and tell the user what is in the library.

Not solved: write a short report the user can send to whoever gave them this. What they did, what the check printed, the last lines of the log, and what you tried. Leave out titles of papers, notes and the user's name.
