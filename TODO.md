# To do

Planned work, roughly in order. Nothing here is started.

## Next
Plan from a look at similar open-source tools (agents-observe, Claude-Code-Agent-Monitor, cc-top, claude-code-kanban and others), Dec 2026.
- [x] **Watch subagents live.** Done: each subagent gets its own row and its tools land there, but Claude Code 2.1.348 sent no `SubagentStart`/`SubagentStop` for a web-fetch agent (forks got both).
- [x] **Tidy rows that never finish.** A subagent is done after `SubagentHandback`, or quiet (and hidden) after 10 silent minutes.
- [x] **Alerts**: waiting for you, stalled, failure bursts, through `notify`, from the board; one sender at a time.
- [x] **Tokens and context per session and agent**, read from the session transcripts (counts only): context % on each row (known windows only), yellow then red as it fills.
- [x] **Select an agent or subagent and see more about what it's doing** (Scott's request): the detail panel under the board, with the board cut to 80 columns.
- [x] **Better done signal:** a subagent is done when its `.meta.json` says `"finished": true`; handback and 10 quiet minutes stay as fallbacks.
- [x] **`armada install` / `armada uninstall`**: shows the exact `settings.json` change and asks before writing it.

## Then (if the board proves useful)
- [x] **A panel beside the chat** (level 2): `/armada` opens a pane, one line per running agent.
- [x] **Label by the work, not only the start folder:** `Fami…→Armada` in the Session cell, "Working in" in the panel.
- [x] **Everything in the board:** the event log is a view in the board (`l`); `armada log`, `armada alerts` and the plain session list are gone.

- [x] **Plan usage, session and week** (Scott's request, Dec 2026): in the board's subtitle and the panel, from a status line script's `usage.json`.

## Not doing
- A systemd service for alerts, and an `armada stats` command: everything stays inside the board (Scott, Dec 2026).

## Maybe later
- [ ] **A browser dashboard** (level 3) with a timeline per agent and replay of past runs.
- [ ] Approve or deny prompts from the board; stop an agent; several machines (forge); Codex.
