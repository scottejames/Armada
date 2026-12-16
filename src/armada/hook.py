"""Claude Code hook: record one line per event for Armada.

Run by Claude Code (async, so it never slows a session) with the event as JSON on stdin.
Standard library only, so it starts fast and needs no environment. Writes names, paths and
short command lines; never prompts, file contents, tool output or error text.
"""
import json
import os
import re
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

LOG_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "armada"
KEEP_DAYS = 7
MAX_WHAT = 100


def _home(path: str) -> str:
    home = os.environ.get("HOME", "")
    return "~" + path[len(home):] if home and path.startswith(home + "/") else path


def _short(text: str) -> str:
    line = text.strip().splitlines()[0] if text.strip() else ""
    return line if len(line) <= MAX_WHAT else line[: MAX_WHAT - 1] + "…"


def what(tool: str, inp: dict) -> str:
    """A short, content-free summary of a tool call: a path, a command line, a name."""
    if not isinstance(inp, dict):
        return ""
    s = lambda k: inp.get(k) if isinstance(inp.get(k), str) else ""
    if tool in ("Read", "Write", "Edit", "NotebookEdit"):
        return _short(_home(s("file_path") or s("notebook_path")))
    if tool == "Bash":
        return _short(s("command"))
    if tool in ("Grep", "Glob"):
        where = _home(s("path"))
        return _short(f"{s('pattern')} in {where}" if where else s("pattern"))
    if tool in ("Agent", "Task"):
        kind = s("subagent_type") or "agent"
        return _short(f"{kind}: {s('description')}" if s("description") else kind)
    if tool == "WebFetch":
        return urlsplit(s("url")).hostname or ""
    if tool == "Skill":
        return _short(s("skill"))
    return ""


def to_record(p: dict, now: float) -> dict:
    """Turn a hook payload into Armada's log record. Pure: no files, no clock."""
    r = {
        "t": now,
        "ev": str(p.get("hook_event_name", "")),
        "sid": str(p.get("session_id", "")),
        "proj": Path(str(p.get("cwd", ""))).name,
        "agent": p.get("agent_type") or "main",
    }
    if p.get("agent_id"):
        r["aid"] = str(p["agent_id"])
    if r["ev"] in ("SessionStart", "UserPromptSubmit", "SubagentStart") and p.get("cwd"):
        r["cwd"] = _home(str(p["cwd"]))  # the folder's path, so the board can tell when work is elsewhere
    if p.get("tool_name"):
        r["tool"] = str(p["tool_name"])
        if p.get("tool_use_id"):
            r["tid"] = str(p["tool_use_id"])
        r["what"] = what(r["tool"], p.get("tool_input"))
    if isinstance(p.get("duration_ms"), (int, float)):
        r["ms"] = p["duration_ms"]
    if r["ev"] == "PostToolUseFailure":
        r["fail"] = True
    if r["ev"] == "SessionEnd" and isinstance(p.get("reason"), str):
        r["reason"] = p["reason"][:30]
    return r


def to_line(r: dict) -> str:
    return json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n"


def write(r: dict, log_dir: Path) -> None:
    """Append to the session's own file: one short write, so concurrent appends never interleave."""
    log_dir.mkdir(parents=True, exist_ok=True)
    name = re.sub(r"[^A-Za-z0-9_-]", "_", r["sid"]) or "unknown"
    with open(log_dir / f"{name}.jsonl", "a", encoding="utf-8") as f:
        f.write(to_line(r))


def prune(log_dir: Path, now: float | None = None) -> None:
    cutoff = (now or time.time()) - KEEP_DAYS * 86400
    for f in log_dir.glob("*.jsonl"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
        except OSError:
            pass


def main(raw: str) -> int:
    try:
        p = json.loads(raw)
        if not isinstance(p, dict) or not p.get("session_id"):
            return 0
        r = to_record(p, time.time())
        write(r, LOG_DIR)
        if r["ev"] == "SessionStart":
            prune(LOG_DIR)
    except Exception:  # never let the log break a session
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.stdin.read()))
