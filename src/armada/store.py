"""Reading Armada's log files and working out who is doing what. No UI here, so it's all testable."""
import json
import time
from dataclasses import dataclass, field
from pathlib import Path

FINISHED = ("done", "ended")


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


def _label(r: dict) -> str:
    return f"{r.get('tool', '')} {r.get('what', '')}".strip()


class Board:
    """Current state of every session and agent, built by applying log records in time order."""

    def __init__(self):
        self._rows: dict[tuple[str, str], Row] = {}

    def _row(self, r: dict, create: bool = True) -> Row | None:
        key = (r["sid"], r.get("aid", ""))
        row = self._rows.get(key)
        if row is None and create:
            row = self._rows[key] = Row(r["sid"], r.get("proj", ""), r.get("agent", "main"), r.get("aid", ""))
        return row

    def apply(self, r: dict) -> None:
        ev, t = r.get("ev"), r.get("t", 0.0)
        if ev == "SubagentStop":
            row = self._row(r, create=False)  # internal agents stop without ever starting: skip them
            if row:
                row.status, row.since, row.doing, row.seen = "done", t, "", t
            return
        if ev == "SessionEnd":
            for row in self._rows.values():
                if row.sid == r["sid"]:
                    row.status, row.since, row.doing, row.seen = "ended", t, "", t
            return
        row = self._row(r)
        row.seen = t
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
        elif ev in ("PostToolUse", "PostToolUseFailure"):
            _, start = row.open.pop(r.get("tid", ""), ("", t))
            row.last, row.last_fail, row.tools = _label(r), bool(r.get("fail")), row.tools + 1
            row.last_ms = r["ms"] if "ms" in r else (t - start) * 1000
            if row.open:
                row.doing, row.since = max(row.open.values(), key=lambda v: v[1])
            else:
                row.doing, row.since = "", t

    def rows(self, project: str | None = None, hide_finished: bool = False) -> list[Row]:
        out = [r for r in self._rows.values()
               if (not project or r.proj == project) and not (hide_finished and r.status in FINISHED)]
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


def log_line(r: dict, label: str) -> str:
    when = time.strftime("%H:%M:%S", time.localtime(r.get("t", 0)))
    took = f" ({r['ms'] / 1000:.1f}s)" if "ms" in r else ""
    fail = " FAILED" if r.get("fail") else ""
    return f"{when}  {label:<16} {r.get('agent', 'main'):<14} {r.get('ev', ''):<18} {_label(r)}{took}{fail}"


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
