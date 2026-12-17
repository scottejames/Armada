"""Reading Armada's log files and working out who is doing what. No UI here, so it's all testable."""
import json
import re
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

FINISHED = ("done", "ended")
QUIET_AFTER = 30 * 60  # a session with no event for this long is shown as quiet
SUBAGENT_QUIET_AFTER = 10 * 60  # a subagent goes quiet sooner, and is then treated as finished
FAIL_MEMORY = 3600  # how long a row remembers its failed tool calls (for failure alerts)
HISTORY_HOURS = 12  # how far back the board and the session list read on start
RECENT = 5  # steps each row remembers for the detail panel
HANDBACK = "SubagentHandback"  # a subagent's last tool call: Claude Code doesn't always send SubagentStop


@dataclass
class Row:
    sid: str
    proj: str
    agent: str
    aid: str = ""
    status: str = "idle"  # working | waiting | idle | done | ended
    since: float = 0.0
    doing: str = ""
    last: str = ""
    last_ms: float | None = None
    last_fail: bool = False
    tools: int = 0
    seen: float = 0.0
    open: dict = field(default_factory=dict)  # tool_use_id -> (label, start time)
    fails: list = field(default_factory=list)  # times of recent failed tool calls
    failed: int = 0  # failed tool calls in all
    started: float = 0.0  # first event seen
    recent: deque = field(default_factory=lambda: deque(maxlen=RECENT))  # (time, step, ms, failed), oldest first
    work: str = ""  # the sibling project folder its latest file step was in; "" for its own folder


def shown_status(row: Row, now: float) -> str:
    """The status to show: as logged, or quiet when a running row has gone silent."""
    if row.status in FINISHED:
        return row.status
    return "quiet" if now - row.seen > (SUBAGENT_QUIET_AFTER if row.aid else QUIET_AFTER) else row.status


def is_finished(row: Row, now: float) -> bool:
    """Done, ended, or a subagent gone quiet (its stop never came)."""
    status = shown_status(row, now)
    return status in FINISHED or (status == "quiet" and bool(row.aid))


def step_path(r: dict) -> str:
    """The path a step works in: a file it reads or edits, where it searches, or a command's leading `cd`."""
    tool, what = r.get("tool", ""), r.get("what", "")
    if tool in ("Read", "Write", "Edit", "NotebookEdit"):
        return what
    if tool in ("Grep", "Glob") and " in " in what:
        return what.rsplit(" in ", 1)[1]
    if tool == "Bash" and (m := re.match(r"cd\s+(['\"]?)([^'\"\s;&]+)\1\s*(?:&&|;|$)", what)):
        return m[2]
    return ""


def work_folder(start: str, path: str) -> str | None:
    """Which project a path is in, seen from the folder a session started in: "" for that folder itself, the
    name of a sibling folder (~/Projects/FamilyBrain -> ~/Projects/Armada gives "Armada"), None for anywhere
    else (/tmp, notes), which doesn't change what the board shows."""
    if not start or not path.startswith(("~/", "/")):
        return None
    if path == start or path.startswith(start.rstrip("/") + "/"):
        return ""
    parent = start.rsplit("/", 1)[0]
    if parent not in ("", "~") and path.startswith(parent + "/"):
        return path[len(parent) + 1:].split("/")[0]
    return None


def _label(r: dict) -> str:
    return f"{r.get('tool', '')} {r.get('what', '')}".strip()


class Board:
    """Current state of every session and agent, built by applying log records in time order."""

    def __init__(self):
        self._rows: dict[tuple[str, str], Row] = {}
        self.starts: dict[str, str] = {}  # session -> path of the folder it started in

    def _row(self, r: dict, create: bool = True) -> Row | None:
        key = (r["sid"], r.get("aid", ""))
        row = self._rows.get(key)
        if row is None and create:
            row = self._rows[key] = Row(r["sid"], r.get("proj", ""), r.get("agent", "main"), r.get("aid", ""),
                                        started=r.get("t", 0.0))
        return row

    def apply(self, r: dict) -> None:
        ev, t = r.get("ev"), r.get("t", 0.0)
        if ev == "SubagentStop":  # internal agents stop without ever starting: finish skips them
            self.finish(r["sid"], r.get("aid", ""), t)
            return
        if ev == "SessionEnd":
            for row in self._rows.values():
                if row.sid == r["sid"]:
                    row.status, row.since, row.doing, row.seen = "ended", t, "", t
            return
        row = self._row(r)
        row.seen = t
        if r.get("cwd") and not row.aid:
            self.starts.setdefault(row.sid, r["cwd"])
        where = work_folder(self.starts.get(row.sid, ""), step_path(r) or r.get("cwd", ""))
        if where is not None:
            row.work = where
        if ev == "SessionStart":
            row.status, row.since = "idle", t
        elif ev in ("UserPromptSubmit", "SubagentStart"):
            row.status, row.since = "working", t
        elif ev == "Stop" and not row.aid:
            row.status, row.since, row.doing = "waiting", t, ""
            row.open.clear()
        elif ev == "PreToolUse":
            row.open[r.get("tid", f"_{t}")] = (_label(r), t)
            row.status, row.doing, row.since = "working", _label(r), t
        elif ev in ("PostToolUse", "PostToolUseFailure") and row.aid and r.get("tool") == HANDBACK:
            self.finish(row.sid, row.aid, t)
        elif ev in ("PostToolUse", "PostToolUseFailure"):
            _, start = row.open.pop(r.get("tid", ""), ("", t))
            if r.get("fail"):
                row.fails = [f for f in row.fails if t - f < FAIL_MEMORY] + [t]
                row.failed += 1
            row.last, row.last_fail, row.tools = _label(r), bool(r.get("fail")), row.tools + 1
            row.last_ms = r["ms"] if "ms" in r else (t - start) * 1000
            row.recent.append((t, row.last, row.last_ms, row.last_fail))
            if row.open:
                row.doing, row.since = max(row.open.values(), key=lambda v: v[1])
            else:
                row.doing, row.since = "", t

    def finish(self, sid: str, aid: str, t: float) -> None:
        """Mark one agent done from outside the hook events (its transcript says it finished)."""
        row = self._rows.get((sid, aid))
        if row and row.status not in FINISHED:
            row.status, row.since, row.doing, row.seen = "done", t, "", t
            row.open.clear()

    def rows(self, project: str | None = None, hide_finished: bool = False, now: float | None = None) -> list[Row]:
        now = time.time() if now is None else now
        out = [r for r in self._rows.values()
               if (not project or r.proj == project) and not (hide_finished and is_finished(r, now))]
        return sorted(out, key=lambda r: (r.proj, r.sid, r.aid != "", r.since))

    def sessions(self) -> dict[str, str]:
        return {r.sid: r.proj for r in self._rows.values()}


def label_sessions(sessions: dict[str, str]) -> dict[str, str]:
    """Project name, plus a short id where one project has several sessions."""
    count: dict[str, int] = {}
    for proj in sessions.values():
        count[proj] = count.get(proj, 0) + 1
    return {sid: f"{proj}·{sid[:4]}" if count[proj] > 1 else proj for sid, proj in sessions.items()}


def ago(seconds: float) -> str:
    s = int(max(seconds, 0))
    if s < 60:
        return f"{s}s"
    if s < 3600:
        return f"{s // 60}m"
    return f"{s // 3600}h{s % 3600 // 60:02d}"


def log_line(r: dict) -> str:
    """One event as a line of the board's log view: time, agent, event, what, how long."""
    when = time.strftime("%H:%M:%S", time.localtime(r.get("t", 0)))
    took = f" ({r['ms'] / 1000:.1f}s)" if "ms" in r else ""
    fail = " FAILED" if r.get("fail") else ""
    return f"{when}  {r.get('agent', 'main'):<12} {r.get('ev', ''):<18} {_label(r)}{took}{fail}"


class Tail:
    """Follows every session's file, returning only whole new lines, merged in time order."""

    def __init__(self, log_dir: Path, since: float = 0.0):
        self.dir, self.since, self.pos = Path(log_dir), since, {}

    def read(self) -> list[dict]:
        out = []
        for f in self.dir.glob("*.jsonl"):
            start = self.pos.get(f, 0)
            try:
                with open(f, "rb") as fh:
                    fh.seek(start)
                    data = fh.read()
            except OSError:
                continue
            whole = data[: data.rfind(b"\n") + 1]
            self.pos[f] = start + len(whole)
            for line in whole.splitlines():
                try:
                    r = json.loads(line)
                except ValueError:
                    continue
                if isinstance(r, dict) and "sid" in r and r.get("t", 0) >= self.since:
                    out.append(r)
        return sorted(out, key=lambda r: r.get("t", 0))
