# To do

Planned work, roughly in order. Nothing here is started.

## Next
- [ ] **Watch subagents live.** Use `armada` during a real multi-agent run and check each subagent gets its own row, that `SubagentStart` and `SubagentStop` pair up, and that tool calls inside a subagent land on its row, not the main one.
- [ ] **Tidy rows that never finish.** A subagent whose `SubagentStop` never arrives (a crash, a killed session) stays "working". Mark it quiet after a while, as the main row is.

## Then (if the board proves useful)
- [ ] **A panel beside the chat** (level 2): the same events shown in a Claude Code plugin panel, one line per running agent.
- [ ] **Label by the work, not only the start folder:** when a session edits files in another project, show both (`FamilyBrain → Armada`).
- [ ] **Token counts per agent**, read from the session transcripts, since hooks don't report tokens.
- [ ] **Notify when an agent is waiting for you** for more than a few minutes.

## Maybe later
- [ ] **A browser dashboard** (level 3) with a timeline per agent and replay of past runs.
- [ ] **Install the hook with a command** (`armada install` / `armada uninstall`) instead of editing `settings.json` by hand.
