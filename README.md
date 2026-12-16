# Armada

A live view of what Claude Code is doing, across every session you have open: which agents and subagents are running, what each is doing right now, and what it last finished.

```
armada                      # the board: one row per session and agent, updated every second
armada FamilyBrain          # the board, one project only
armada log                  # every event as it happens (last 10 minutes first)
armada log Drawer --since 1h
armada sessions             # what's running now
```

On the board: `q` quit, `h` show or hide finished agents and ended sessions, `p` next project, `a` all projects.

## How it works
1. **A hook** (`src/armada/hook.py`) runs on each Claude Code event: session start and end, each prompt, before and after each tool, subagent start and stop, and stop. It runs in the background (`async`), so it never slows a session, and uses only the standard library, so it starts in about 40 ms.
2. It appends one JSON line to **that session's own file** in `~/.cache/armada/<session>.jsonl`. Several CLIs can run at once without sharing a file. Files older than 7 days are removed when a session starts.
3. **The viewer** (`armada`, Textual) reads every file, merges the events in time order and works out each agent's state (`src/armada/store.py`).

A session is labelled by the folder it started in. A session started in one project but working in another shows under the first; the file paths in each line show where it's working.

## What's logged, and what isn't
Logged: time, event, session id, the session's folder name, agent type and id, tool name, how long it took, whether it failed, and a short summary: a file path (home shown as `~`), a command's first line (at most 100 characters), a search pattern, a subagent's type and description, a web page's site name, a skill's name.

Never logged: prompts, Claude's replies, file contents, edits, tool output, error text, search queries or full URLs. `tests/test_hook.py` checks this for every tool and event.

## Install
```
uv tool install --editable ~/Projects/Armada
```
Then add the hook to `~/.claude/settings.json`, under `"hooks"`, for each of `SessionStart`, `SessionEnd`, `UserPromptSubmit`, `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `Stop`, `SubagentStart` and `SubagentStop`:
```json
{ "hooks": [ { "type": "command", "command": "/usr/bin/python3 $HOME/Projects/Armada/src/armada/hook.py", "async": true } ] }
```
Sessions already open pick it up when restarted.

## Remove
1. Delete the `"hooks"` entries above from `~/.claude/settings.json`.
2. `uv tool uninstall armada`
3. `rm -r ~/.cache/armada`

## Develop
```
uv run pytest
```

See [CHANGELOG.md](CHANGELOG.md) for what has changed and [TODO.md](TODO.md) for what is planned. MIT licensed.
