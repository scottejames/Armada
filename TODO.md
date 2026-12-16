# To do

Planned work, roughly in order. Nothing here is started.

## Next
Plan from a look at similar open-source tools (agents-observe, Claude-Code-Agent-Monitor, cc-top, claude-code-kanban and others), Dec 2026.
- [x] **Watch subagents live.** Done: each subagent gets its own row and its tools land there, but Claude Code 2.1.348 sent no `SubagentStart`/`SubagentStop` for a web-fetch agent (forks got both).
- [x] **Tidy rows that never finish.** A subagent is done after `SubagentHandback`, or quiet (and hidden) after 10 silent minutes.
- [x] **Alerts**: waiting for you, stalled, failure bursts, through `notify`, from the board or `armada alerts`; one sender at a time.
- [x] **Tokens and context per session and agent**, read from the session transcripts (counts only): context % on each row (known windows only), yellow then red as it fills.
- [ ] **Select an agent or subagent and see more about what it's doing** (Scott's request): pick a row and open a detail view: its task (a subagent's description), its steps in order with durations and failures, what's running now, tool counts, and tokens and context once step 3 is in. Also subagents shown under the agent that started them. Note: each subagent's `subagents/agent-<id>.meta.json` holds its description, the parent's tool call id and a `finished` flag, a better done signal than the handback.
- [ ] **`armada install` / `armada uninstall`**: shows the exact `settings.json` change and asks before writing it.
- [ ] **`armada stats`**: counts, failures and typical durations per project and tool over 7 days.

## Then (if the board proves useful)
- [ ] **A panel beside the chat** (level 2): the same events shown in a Claude Code plugin panel, one line per running agent.
- [ ] **Label by the work, not only the start folder:** when a session edits files in another project, show both (`FamilyBrain → Armada`).
- [ ] **Run alerts as a service** (systemd user unit), so they don't need a terminal open.

## Maybe later
- [ ] **A browser dashboard** (level 3) with a timeline per agent and replay of past runs.
- [ ] Approve or deny prompts from the board; stop an agent; several machines (forge); Codex.
