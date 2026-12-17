# Armada

A live view of what Claude Code is doing, across every session you have open: which agents and subagents are running, what each is doing right now, and what it last finished.

```
armada                      # the board: one row per session and agent, updated every second
armada FamilyBrain          # the board, one project only
armada --no-alerts          # the board without phone alerts
```

The board fits an 80-column terminal: Session (named once, its subagents under it), Agent, Status, For, Ctx and Activity (what it's doing now, or the last step it finished, ✓ or a red ✗; cut with … to fit, longer on a wider terminal). Below it, a panel shows the selected row in full: a subagent's task, what it's doing, its last step, steps and failures, context, tokens written, its last 5 steps and its session. `l` switches the panel to the selected session's log: its latest events (up to 50, as many as fit), newest at the bottom, failures in red; `l` again goes back.

Keys: arrows pick a row, `d` or Enter show or hide the panel, `l` detail or log, `q` quit, `h` show or hide finished agents and ended sessions, `p` next project, `a` all projects.

## Beside the chat
`/armada` in Claude Code opens a pane beside the chat with your plan usage (see below) at the top, then one line per running agent: session, agent, status and how long, context, and what it's doing. It asks `armada sessions --json` every 2 seconds while the pane is open (nothing runs while it's closed), so it always agrees with the board. The mod is in `mod/armada-panel/`; to install it for every session:
```
claude plugin marketplace add ~/Projects/Armada
claude plugin install armada-panel
```
It's read from this folder, so edits arrive with `/reload-plugins`. Remove with `claude plugin uninstall armada-panel` and `claude plugin marketplace remove armada`. Its tests: `claude plugin test mod/armada-panel`.

## Tokens
The Ctx column shows how full each session's and subagent's context is; the panel adds the exact count and the tokens it has written. They come from Claude Code's own transcripts (`~/.claude/projects/`), since hooks don't report tokens: Armada reads only the counts in each response, never the text, and stores nothing. Ctx is a percentage when the model's window is known (Opus 5.5: 1M), yellow at 70% and red at 85%; for other models it's the token count. A subagent's task comes from the small `.meta.json` file Claude Code keeps beside its transcript. Set `ARMADA_CONTEXT_LIMIT` (in tokens) to use your own window. Forked subagents start with their parent's context, so they begin near its size.

## Plan usage
The board's subtitle and the top of the `/armada` panel show how much of your plan you've used: `Session 23% · Week 41%` (the 5-hour and 7-day limits). If the figures are more than 5 minutes old, `(as of 14:05)` says when they're from. A window that has reset since is left out.

Claude Code gives these figures only to a status line command, not to hooks or transcripts, and only on Pro, Max and Ultra plans, after a session's first reply. So Armada comes with one, `src/armada/statusline.py` (standard library only, like the hook). It shows the line under the chat, `Session 23% · resets 14:00 │ Week 41% · resets Mon 09:00` (green, yellow at 70%, red at 90%), and saves the figures to `~/.cache/armada/usage.json` (`{"saved_at": …, "five_hour": {"used_percentage": …, "resets_at": …}, "seven_day": {…}}`, percentages and times only), which the board and panel read (`src/armada/usage.py`). Without a status line writing that file, the usage is simply not shown.

`armada install` doesn't set the status line, since you may have your own. Add it to `~/.claude/settings.json` yourself; `refreshInterval` keeps the figures fresh while a session is idle:
```json
"statusLine": { "type": "command", "command": "/usr/bin/python3 $HOME/Projects/Armada/src/armada/statusline.py", "refreshInterval": 30 }
```
To keep your own status line instead, have it write `usage.json` in the same form.

## Alerts
The board sends a phone alert, through the `notify` command, when:
- Claude has waited for you for 5 minutes; once per wait,
- Claude is working, with no tool or subagent running, but nothing has happened for 15 minutes; once per stall,
- an agent has 3 failed steps within 5 minutes; at most every 30 minutes.

A wait or stall already going on when the board opens doesn't alert; the next one does. The board's subtitle shows whether alerts are on and the last one sent. `armada --no-alerts` turns them off.

Only one board sends at a time (it holds `~/.cache/armada/alerts.lock`), so two boards never alert twice; if that one closes, another takes over. Alerts name the project and agent, nothing else, and are only sent while a board is open. Set `ARMADA_NOTIFY` to use another command (it's given a title and a message).

## How it works
1. **A hook** (`src/armada/hook.py`) runs on each Claude Code event: session start and end, each prompt, before and after each tool, subagent start and stop, and stop. It runs in the background (`async`), so it never slows a session, and uses only the standard library, so it starts in about 40 ms.
2. It appends one JSON line to **that session's own file** in `~/.cache/armada/<session>.jsonl`. Several CLIs can run at once without sharing a file. Files older than 7 days are removed when a session starts.
3. **The viewer** (`armada`, Textual) reads every file, merges the events in time order and works out each agent's state (`src/armada/store.py`).

Claude Code doesn't send `SubagentStart` or `SubagentStop` for every agent (2.1.348 sent neither for a web-fetch agent), so a subagent also counts as done when the `.meta.json` file Claude Code keeps beside its transcript says `"finished": true`, after its last step (`SubagentHandback`), or once it has been silent for 10 minutes. A session silent for 30 minutes shows as quiet.

A session is labelled by the folder it started in. When its latest file step (a file it reads or edits, a search, or a command starting `cd`) is in a sibling folder, the board shows both, like `Fami…→Armada`, and the panel says "Working in Armada (started in FamilyBrain)". Steps outside (/tmp, notes) don't change it. For this the hook also records the start folder's path (home as `~`) on session start, each prompt and subagent start.

## What's logged, and what isn't
Logged: time, event, session id, the session's folder name, agent type and id, tool name, how long it took, whether it failed, and a short summary: a file path (home shown as `~`), a command's first line (at most 100 characters), a search pattern, a subagent's type and description, a web page's site name, a skill's name.

Armada also reads token counts from Claude Code's transcripts (see Tokens), and nothing else from them.

Never logged: prompts, Claude's replies, file contents, edits, tool output, error text, search queries or full URLs. `tests/test_hook.py` checks this for every tool and event.

## Install
```
uv tool install --editable ~/Projects/Armada
armada install
```
`armada install` adds Armada's hook to `~/.claude/settings.json` for each of `SessionStart`, `SessionEnd`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `Stop`, `SubagentStart` and `SubagentStop`. It shows the exact change and asks before writing, keeps the old file as `settings.json.armada-backup`, and touches nothing else. Each entry looks like this:
```json
{ "hooks": [ { "type": "command", "command": "/usr/bin/python3 $HOME/Projects/Armada/src/armada/hook.py", "async": true } ] }
```
Sessions already open pick it up when restarted.

## Remove
1. `armada uninstall` (shows the change and asks first; removes only Armada's entries)
2. `uv tool uninstall armada`
3. `rm -r ~/.cache/armada`

## Develop
```
uv run pytest
claude plugin test mod/armada-panel
```

See [CHANGELOG.md](CHANGELOG.md) for what has changed and [TODO.md](TODO.md) for what is planned. MIT licensed.
