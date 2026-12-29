---
name: library-setup
description: Sets up the research library on a Windows computer, step by step, for someone who is not technical. Also continues a setup after a restart. Use when the library is not installed yet.
allowed-tools: Bash(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1), PowerShell(powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1)
---

# Set up the research library

The user may never have used a terminal. You run everything, they only answer questions and click.

## How to talk
- Plain words, short, in their language. Say what happens next, how long it takes, and what they will see. No words like container, WSL, image or port, unless Windows shows them. Then say what they mean.
- One step at a time. Never show commands to copy, never paste raw output or error messages.
- Ask before the first installation. Then keep going without asking again, except where it says so below.

## Steps

On Linux, follow "Set up on Linux" in `README.md` instead, then continue at "When it is ready". The rest here is for Windows. Other systems are not supported.

Run the check, do what `next` says, and check again until it says `ready`:

`powershell -NoProfile -ExecutionPolicy Bypass -File scripts/windows/check.ps1`

Run the other scripts the same way, from the project folder. Give install, setup and start 10 minutes to finish.

| `next` | Do |
|---|---|
| `install` | Explain: two free programs are needed, WSL (a part of Windows) and Podman, about 1 to 2 GB. Windows asks for permission, they should click Yes. Ask if that is fine, then run `scripts/windows/install.ps1`. |
| `restart` | They have to restart the computer: Start > Power > **Restart**, not Shut down. Save open work first. Then open Claude Code in this folder again and type `/library-setup`, it continues where it stopped. End here. |
| `turn_on_virtualization` | A setting of the computer is off that Podman needs ("virtualization", also called VT-x, AMD-V or SVM). It is changed in the menu before Windows starts. Find out the model of the computer, look up the exact steps for it, and explain them calmly. If they are unsure, suggest asking someone from IT. End here. |
| `setup` | Ask where PDFs and backups should go. Suggest the folder "Research Library" in their documents. Explain that the first time takes 5 to 10 minutes. Run `scripts/windows/setup.ps1`, with `-Library "<folder>"` if they want another one. |
| `start` | Run `scripts/windows/start.ps1`. |
| `broken` | Continue with the instructions in `.claude/skills/library-fix/SKILL.md`. |
| `ready` | Continue below. |

The same step fails twice: stop, and go to `.claude/skills/library-fix/SKILL.md`.

## When it is ready

1. Call `library_status` of research-link. If there is no such tool, Claude has to be opened again to see the library: ask them to close Claude Code, open it in this folder, allow "research-link" if asked, and type `/library`. End here.
2. Add a first paper together. Ask for one they are working with, as a link, a DOI or a PDF. A PDF goes into the `inbox` folder, name the full path.
3. Show that it works: say what the paper is, how many references were found, and answer one question about it with the exact passage.
4. Windows only: if `chat_tab` in the check is `not connected`, offer to connect the Chat tab of the Claude app too, so that they can ask there as well. If they want it, run `scripts/windows/connect-chat.ps1`. Then they have to quit the Claude app completely, also its icon next to the clock, and open it again. If this conversation runs in the same app, say so first: it closes too, and nothing is lost.
5. Tell them the three things to remember: they can just ask in normal words, `/library` shows what is possible (in the Code tab), and the library starts with Windows by itself.
