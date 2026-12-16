"""Phone alerts: when an agent waits for you, stalls, or keeps failing. Sent while the board or `armada alerts` runs.

The rules are pure (board state and a clock in, messages out) so they can be tested; sending is a
separate command, `notify` by default, given a title and one short line. Messages carry project
and agent names only. Only one armada process sends at a time: the one holding the lock.
"""
import fcntl
import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from armada.store import Board, ago, shown_status

NOTIFY = os.environ.get("ARMADA_NOTIFY", "notify")
LOCK_NAME = "alerts.lock"


@dataclass
class Rules:
    wait_after: float = 5 * 60  # the main agent has waited for you this long
    stall_after: float = 15 * 60  # the main agent is working, no tool running, and nothing has happened for this long
    fail_burst: int = 3  # this many failed tool calls ...
    fail_window: float = 5 * 60  # ... within this long
    cooldown: float = 30 * 60  # repeat a failure alert for one agent no sooner than this


FORGET_AFTER = 24 * 3600  # drop the record of an alert sent this long ago
HEARTBEAT = 5 * 60  # `armada alerts` prints a still-watching line this often


class Alerts:
    """Decides which alerts are due. Each waiting or stalled spell alerts once; failures have a cooldown.

    Subagents get failure alerts only: they never wait for you, and one silent for 10 minutes counts as finished.
    """

    def __init__(self, rules: Rules | None = None):
        self.rules = rules or Rules()
        self.sent: dict[tuple, float] = {}
        self.primed = False

    def _check(self, row, now: float) -> tuple[tuple, float | None, str, str] | None:
        """(key, repeat after or None for once, kind, message) for the alert this row is due, if any."""
        rules = self.rules
        if not row.aid and row.status == "waiting" and now - row.since >= rules.wait_after:
            return (row.sid, "", "waiting", row.since), None, "waiting", f"Waiting for you for {ago(now - row.since)}"
        if (not row.aid and row.status == "working" and not row.open
                and now - row.seen >= rules.stall_after):  # a running tool or subagent is not a stall
            return (row.sid, "", "stalled", row.seen), None, "stalled", f"No activity for {ago(now - row.seen)}"
        recent = sum(now - f <= rules.fail_window for f in row.fails)
        if recent >= rules.fail_burst:
            return (row.sid, row.aid, "failing"), rules.cooldown, "failing", f"{recent} failed steps in {ago(rules.fail_window)}"
        return None

    def due(self, board: Board, labels: dict[str, str], now: float) -> list[tuple[str, str]]:
        """(title, message) pairs to send now. The first call only notes what is already true."""
        self.sent = {k: t for k, t in self.sent.items() if now - t < FORGET_AFTER}
        out = []
        for row in board.rows(hide_finished=True, now=now):
            found = self._check(row, now)
            if not found:
                continue
            key, repeat_after, kind, message = found
            if key in self.sent and (repeat_after is None or now - self.sent[key] < repeat_after):
                continue
            self.sent[key] = now
            if self.primed:
                who = labels.get(row.sid, row.proj) + (f" {row.agent}" if row.aid else "")
                out.append((f"Claude {kind}: {who}", message))
        self.primed = True
        return out

    def watching(self, board: Board, labels: dict[str, str], now: float) -> list[str]:
        """One line per live session: its state, and a note when its current wait or stall won't alert again."""
        lines = []
        for row in board.rows(hide_finished=True, now=now):
            if row.aid:
                continue
            line = f"{labels.get(row.sid, row.proj):<24} {shown_status(row, now)} {ago(now - row.since)}"
            spell = {"waiting": row.since, "working": row.seen}.get(row.status)
            if (row.sid, "", "stalled" if row.status == "working" else row.status, spell) in self.sent:
                line += "  (already alerted or already true at start: no alert until the next one)"
            lines.append(line)
        return lines


def send(title: str, message: str, command: str = NOTIFY) -> bool:
    """Run the notify command; False (never an exception) if it's missing or fails."""
    path = shutil.which(command)
    if not path:
        return False
    try:
        return subprocess.run([path, title, message], capture_output=True, timeout=30).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def take_lock(log_dir: Path):
    """The send lock, as an open file to keep while sending; None if another armada holds it.

    The lock goes when the file is closed or the process exits, so another armada can take over."""
    log_dir.mkdir(parents=True, exist_ok=True)
    f = open(log_dir / LOCK_NAME, "a")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return None
    return f
