# Changelog

What changed in Armada, newest first.

## Unreleased
- **Everything in the board.** `l` switches the panel under the table to the selected session's log (its latest events, failures in red). `armada log`, `armada alerts` and the plain `armada sessions` list are gone: the board shows and sends all of it. `armada sessions --json` stays for the panel beside the chat.
- **A panel beside the chat** (`mod/armada-panel/`, a Claude Code mod): `/armada` opens a pane with one line per running agent, refreshed every 2 seconds from `armada sessions --json` while it's open. `armada sessions --json` is new, giving each row as the board writes it.
- **`armada install` / `armada uninstall`:** add or remove Armada's hook in `~/.claude/settings.json`. Shows the exact change, asks first, keeps a backup, writes all at once, and touches only Armada's own entries. Running install twice changes nothing.
- **Label by the work:** when a session's latest file step is in a sibling project folder, its Session cell shows both (`Fami…→Armada`) and the panel says where it's working. The hook now records the start folder's path (home as `~`) on session start, prompts and subagent start.
- **Subagents finish on Claude Code's own record:** a subagent is done as soon as its `.meta.json` says `"finished": true`, on the board, in alerts and in `armada sessions`. The handback and 10 silent minutes stay as fallbacks.
- **The board fits 80 columns, with a detail panel.** Six columns (Session, Agent, Status, For, Ctx, Activity); Activity joins "doing now" and "last done" and is cut to fit. Arrow keys pick a row and a panel below lays it out in full: task, doing, last done, steps and failures, context, tokens written, last 5 steps, session. `d` or Enter show or hide it. Replaces the Doing now, Last done, Tools, Context and Out columns.
- **Tokens on the board:** Context (tokens in use, with a percentage when the model's window is known, yellow at 70%, red at 85%) and Out (tokens written) for every session and subagent, read from Claude Code's transcripts. Counts only, never text. `ARMADA_CONTEXT_LIMIT` sets the window by hand.
- **The board sends alerts too**, on by default (`--no-alerts` to turn off), with alerts on or off and the last one sent in its subtitle. Only one armada sends at a time, through a lock file, so two boards or a board plus `armada alerts` never alert twice; if that one closes, another takes over.
- **`armada alerts` shows it's alive:** on start it lists the sessions it watches and marks any already waiting (no alert for that wait); every 5 minutes it prints a still-watching line.
- **Subagents finish properly.** Claude Code 2.1.348 sent no `SubagentStart` or `SubagentStop` for a web-fetch agent (forked agents did get them), so its row stayed "working" forever. A subagent is now done after its `SubagentHandback` step, and one silent for 10 minutes goes quiet and is hidden with the finished rows.
- **`armada alerts`**: phone alerts through `notify` when Claude has waited for you (5 minutes by default), Claude stalls with no tool running (15 minutes), or failures bunch up (3 in 5 minutes). Project and agent names only. `--dry-run` prints instead. `armada sessions` now shows silent sessions as quiet, as the board does.

## 0.1.0 (16 Dec 2026): first version
- **Hook** (`src/armada/hook.py`): records one JSON line per Claude Code event (session start and end, each prompt, before and after each tool, tool failures, subagent start and stop, stop) to each session's own file in `~/.cache/armada/`. Standard library only, about 40 ms, run in the background (`async`) so it never slows a session. Files older than 7 days are removed when a session starts.
- **Privacy:** only names and paths are logged: the tool, a file path (home shown as `~`), a command's first line (at most 100 characters), a search pattern, a subagent's type and description, a web page's site name, a skill's name. Never prompts, replies, file contents, edits, tool output, error text, search queries or full URLs. Tested for every tool and event.
- **Several CLIs at once:** one log file per session, so concurrent sessions never share a file. Sessions are labelled by the folder they started in, with a short id when two share a folder.
- **`armada`**: a full-screen Textual board with one row per session and agent: status (working, thinking, waiting for you, idle, quiet, done, ended), what it's doing now and for how long, its last finished step with duration and failures, and a tool count. Keys: `q` quit, `h` show or hide finished, `p` next project, `a` all projects.
- **`armada log`**: every event as it happens, one colour per session, failures in red; filter by project, `--since` to look back.
- **`armada sessions`**: what's running now, with its subagents.
- 32 tests (`uv run pytest`), including the board's keys through Textual's test pilot.
