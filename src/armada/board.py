"""The full-screen board: one row per session and agent, updated in place."""
import time

from rich.text import Text
from textual.app import App, ComposeResult
from textual.widgets import DataTable, Footer, Header

from armada.hook import LOG_DIR
from armada.store import Board, Tail, ago, label_sessions

STATUS_STYLE = {"working": "bold green", "waiting": "yellow", "idle": "cyan", "done": "dim", "ended": "dim"}
QUIET_AFTER = 30 * 60  # no event for this long: shown as quiet


class ArmadaApp(App):
    TITLE = "Armada"
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("h", "toggle_finished", "Show/hide finished"),
        ("p", "next_project", "Next project"),
        ("a", "all_projects", "All projects"),
    ]

    def __init__(self, project: str | None = None, history_hours: float = 12):
        super().__init__()
        self.state = Board()
        self.tail = Tail(LOG_DIR, since=time.time() - history_hours * 3600)
        self.project, self.hide_finished = project, True

    def compose(self) -> ComposeResult:
        yield Header()
        yield DataTable(cursor_type="row", zebra_stripes=True)
        yield Footer()

    def on_mount(self) -> None:
        self.query_one(DataTable).add_columns("Session", "Agent", "Status", "Doing now", "For", "Last done", "Tools")
        self.refresh_rows()
        self.set_interval(1.0, self.refresh_rows)

    def refresh_rows(self) -> None:
        for r in self.tail.read():
            self.state.apply(r)
        now = time.time()
        labels = label_sessions(self.state.sessions())
        table = self.query_one(DataTable)
        table.clear()
        for row in self.state.rows(self.project, self.hide_finished):
            status = "quiet" if now - row.seen > QUIET_AFTER and row.status not in ("done", "ended") else row.status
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
            )
        self.sub_title = (self.project or "all projects") + (" · hiding finished" if self.hide_finished else "")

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
