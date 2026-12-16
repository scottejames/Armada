"""The full-screen board: one row per session and agent, updated in place. Also sends phone alerts."""
import shutil
import time
from functools import partial

from rich.text import Text
from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header

from armada.alerts import NOTIFY, Alerts, send, take_lock
from armada.hook import LOG_DIR
from armada.store import HISTORY_HOURS, Board, Tail, ago, label_sessions, shown_status
from armada.transcripts import ALARM_AT, WARN_AT, Transcripts, Usage, tokens

STATUS_STYLE = {"working": "bold green", "waiting": "yellow", "idle": "cyan", "done": "dim", "ended": "dim"}


def usage_cells(usage: Usage | None) -> tuple[Text, str]:
    """Context as tokens, plus a percentage (yellow, then red, as it fills) when the window is known; output tokens."""
    if usage is None or not usage.outputs:
        return Text(""), ""
    share = usage.share()
    if share is None:
        return Text(tokens(usage.context)), tokens(usage.output)
    style = "bold red" if share >= ALARM_AT else "yellow" if share >= WARN_AT else ""
    return Text(f"{tokens(usage.context)} {share:.0%}", style=style), tokens(usage.output)


class ArmadaApp(App):
    TITLE = "Armada"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("h", "toggle_finished", "Show/hide finished"),
        ("p", "next_project", "Next project"),
        ("a", "all_projects", "All projects"),
    ]

    def __init__(self, project: str | None = None, history_hours: float = HISTORY_HOURS, alerts: bool = True):
        super().__init__()
        self.state = Board()
        self.tail = Tail(LOG_DIR, since=time.time() - history_hours * 3600)
        self.project, self.hide_finished = project, True
        self.alerts = Alerts() if alerts else None
        self.can_send = alerts and bool(shutil.which(NOTIFY))
        self.alert_lock, self.last_alert = None, ""
        self.transcripts = Transcripts()

    def compose(self) -> ComposeResult:
        yield Header()
        yield DataTable(cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("Session", "Agent", "Status", "Doing now", "For", "Last done", "Tools", "Context", "Out")
        self.refresh_rows()
        self.set_interval(1.0, self.refresh_rows)

    def refresh_rows(self) -> None:
        for r in self.tail.read():
            self.state.apply(r)
        now = time.time()
        labels = label_sessions(self.state.sessions())
        self.check_alerts(labels, now)
        table = self.query_one(DataTable)
        table.clear()
        for row in self.state.rows(self.project, self.hide_finished, now):
            status = shown_status(row, now)
            if row.status == "working" and not row.doing:
                doing = Text("thinking…", style="italic")
            else:
                doing = Text(row.doing)
            last = Text(row.last)
            if row.last_ms is not None:
                last.append(f" {row.last_ms / 1000:.1f}s", style="dim")
            if row.last_fail:
                last.append(" failed", style="bold red")
            table.add_row(
                labels.get(row.sid, row.proj),
                ("  ↳ " if row.aid else "") + row.agent,
                Text(status, style=STATUS_STYLE.get(status, "dim")),
                doing,
                ago(now - row.since),
                last,
                str(row.tools),
                *usage_cells(self.transcripts.get(row.sid, row.aid)),
            )
        self.sub_title = " · ".join(filter(None, [
            self.project or "all projects", "hiding finished" if self.hide_finished else "", self.alert_note()]))

    def check_alerts(self, labels: dict[str, str], now: float) -> None:
        """Work out due alerts every refresh; send them only while this armada holds the send lock."""
        if not self.alerts:
            return
        if self.can_send and not self.alert_lock:
            self.alert_lock = take_lock(LOG_DIR)
        for title, message in self.alerts.due(self.state, labels, now):
            if self.alert_lock:
                self.run_worker(partial(send, title, message), thread=True)  # notify can take seconds: off the UI
                self.last_alert = f"{time.strftime('%H:%M', time.localtime(now))} {title}"

    def alert_note(self) -> str:
        if not self.alerts:
            return "alerts off"
        if not self.can_send:
            return f"alerts: no {NOTIFY} command"
        note = "alerts on" if self.alert_lock else "alerts sent by another armada"
        return note + (f" · last: {self.last_alert}" if self.last_alert else "")

    def action_toggle_finished(self) -> None:
        self.hide_finished = not self.hide_finished
        self.refresh_rows()

    def action_next_project(self) -> None:
        projects = sorted(set(self.state.sessions().values()))
        if projects:
            i = projects.index(self.project) + 1 if self.project in projects else 0
            self.project = projects[i % len(projects)]
            self.refresh_rows()

    def action_all_projects(self) -> None:
        self.project = None
        self.refresh_rows()
