"""Token counts per session and agent, read from Claude Code's own transcripts. Counts only, never text.

Hooks don't report tokens, but each response in a transcript carries its usage. A session's transcript is
`<config>/projects/<folder>/<session>.jsonl`; a subagent's is `<session>/subagents/agent-<id>.jsonl` beside it.
"""
import json
import os
from dataclasses import dataclass, field
from pathlib import Path

CLAUDE_DIR = Path(os.environ.get("CLAUDE_CONFIG_DIR", Path.home() / ".claude"))
# Context windows that are known for sure, by model id; others show a count but no percentage.
WINDOWS = {"claude-opus-5-5": 1_000_000}
WARN_AT, ALARM_AT = 0.70, 0.85  # share of the window at which context shows yellow, then red


@dataclass
class Usage:
    model: str = ""
    context: int = 0  # tokens the latest response read: how full the context is
    outputs: dict = field(default_factory=dict)  # response id -> output tokens (a response can span lines)

    @property
    def output(self) -> int:
        return sum(self.outputs.values())

    def window(self) -> int | None:
        override = os.environ.get("ARMADA_CONTEXT_LIMIT", "")
        return int(override) if override.isdigit() and int(override) > 0 else WINDOWS.get(self.model)

    def share(self) -> float | None:
        """How full the context is, 0 to 1; None when the model's window isn't known."""
        window = self.window()
        return self.context / window if window else None


def apply_line(usage: Usage, line: bytes) -> None:
    """Take the counts from one transcript line, if it's a response. Text in the line is never kept."""
    try:
        r = json.loads(line)
    except ValueError:
        return
    m = r.get("message") if isinstance(r, dict) else None
    u = m.get("usage") if isinstance(m, dict) else None
    if not isinstance(u, dict):
        return
    n = lambda k: u.get(k) if isinstance(u.get(k), int) else 0
    usage.model = str(m.get("model") or usage.model)
    usage.context = n("input_tokens") + n("cache_creation_input_tokens") + n("cache_read_input_tokens")
    usage.outputs[str(m.get("id") or len(usage.outputs))] = n("output_tokens")


class Transcripts:
    """Follows transcripts as they grow, reading only whole new lines; one Usage per (session, agent id)."""

    def __init__(self, claude_dir: Path = CLAUDE_DIR):
        self.dir = Path(claude_dir) / "projects"
        self.usage: dict[tuple[str, str], Usage] = {}
        self.paths: dict[tuple[str, str], Path] = {}
        self.pos: dict[Path, int] = {}
        self.tasks: dict[Path, str] = {}

    def _path(self, sid: str, aid: str) -> Path | None:
        key = (sid, aid)
        if key not in self.paths:
            name = f"{sid}/subagents/agent-{aid}.jsonl" if aid else f"{sid}.jsonl"
            found = next(self.dir.glob(f"*/{name}"), None) if sid and "/" not in sid + aid else None
            if found is None:
                return None  # not written yet: look again next time
            self.paths[key] = found
        return self.paths[key]

    def task(self, sid: str, aid: str) -> str:
        """A subagent's task, as its description in the `.meta.json` beside its transcript; "" if unknown."""
        path = self._path(sid, aid) if aid else None
        if path is None:
            return ""
        if path not in self.tasks:
            try:
                meta = json.loads(path.with_name(f"agent-{aid}.meta.json").read_text())
                self.tasks[path] = str(meta.get("description") or "") if isinstance(meta, dict) else ""
            except (OSError, ValueError):
                return ""  # not written yet: try again next time
        return self.tasks[path]

    def get(self, sid: str, aid: str = "") -> Usage | None:
        """The latest counts for a session (aid "") or one of its subagents; None if no transcript is found."""
        path = self._path(sid, aid)
        if path is None:
            return None
        usage = self.usage.setdefault((sid, aid), Usage())
        start = self.pos.get(path, 0)
        try:
            with open(path, "rb") as f:
                f.seek(start)
                data = f.read()
        except OSError:
            return usage
        whole = data[: data.rfind(b"\n") + 1]
        self.pos[path] = start + len(whole)
        for line in whole.splitlines():
            if b'"usage"' in line:  # cheap skip for the many lines that aren't responses
                apply_line(usage, line)
        return usage


def tokens(n: int) -> str:
    """1234 -> 1.2k, 143000 -> 143k, 1200000 -> 1.2M, 1000000 -> 1M."""
    if n < 1000:
        return str(n)
    if n < 10_000:
        return f"{n / 1000:.1f}k"
    if n < 1_000_000:
        return f"{n // 1000}k"
    return f"{n / 1_000_000:.1f}".removesuffix(".0") + "M"
