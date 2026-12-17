"""The full-screen board: one row per session and agent, fitting 80 columns, with a panel under the table for
the selected row (its detail, or its session's event log). Also sends phone alerts."""
import shutil
import time
from collections import deque
from functools import partial

from rich.console import Group
from rich.table import Table
from rich.text import Text
from textual.app import App, ComposeResult
from textual.css.query import NoMatches
from textual.widgets import DataTable, Footer, Header, Static

from armada.alerts import NOTIFY, Alerts, send, take_lock
from armada.hook import LOG_DIR
from armada.store import HISTORY_HOURS, Board, Row, Tail, ago, label_sessions, log_line, shown_status
from armada import usage
from armada.transcripts import ALARM_AT, WARN_AT, Transcripts, Usage, mark_finished, tokens

STATUS_STYLE = {"working": "bold green", "waiting": "yellow", "idle": "cyan", "done": "dim", "ended": "dim"}
# Fixed columns, (name, width); Activity takes what's left. DataTable pads each column by one on both sides.
COLUMNS = [("Session", 12), ("Agent", 12), ("Status", 7), ("For", 4), ("Ctx", 4)]
MIN_ACTIVITY = 12
LOG_LINES = 50  # events kept per session for the log view


def fit(text: str | Text, width: int) -> Text:
    """Cut to the width with … at the end."""
    text = text.copy() if isinstance(text, Text) else Text(text)
    text.truncate(width, overflow="ellipsis")
    return text


def activity_width(screen_width: int) -> int:
    used = sum(w + 2 for _, w in COLUMNS) + 2 + 1  # Activity's own padding, and the scrollbar
    return max(MIN_ACTIVITY, screen_width - used)


def session_cell(label: str, work: str, width: int = 12) -> Text:
    """The session's name, or where it started → where it's working, the second kept whole where it can be."""
    if not work or work == label:
        return fit(label, width)
    keep = min(len(work), width - 4)
    return fit(label, width - 1 - keep) + Text("→") + fit(work, keep)


def step(label: str, ms: float | None, failed: bool) -> Text:
    """A finished step: ✓ or a red ✗, then the step and how long it took."""
    out = Text()
    out.append("✗ " if failed else "✓ ", style="bold red" if failed else "green")
    out.append(label)
    out.append(" failed" if failed else (f"  {ms / 1000:.1f}s" if ms is not None else ""), style="dim")
    return out


def activity(row: Row) -> Text:
    """What it's doing now, or (dimmed) the last thing it finished."""
    if row.status == "working" and row.doing:
        return Text(row.doing)
    if row.status == "working":
        return Text("thinking…", style="italic")
    if row.last:
        return Text.assemble(step(row.last, row.last_ms, row.last_fail), style="dim")
    return Text("")


def context_cell(usage: Usage | None) -> Text:
    """A percentage when the window is known (yellow, then red, as it fills), otherwise tokens."""
    if usage is None or not usage.outputs:
        return Text("")
    share = usage.share()
    if share is None:
        return Text(tokens(usage.context))
    style = "bold red" if share >= ALARM_AT else "yellow" if share >= WARN_AT else ""
    return Text(f"{share:.0%}", style=style)


def detail(row: Row, label: str, usage: Usage | None, task: str, now: float) -> Group:
    """The selected row, laid out as label/value rows. Values wrap to the panel's width; recent steps are cut."""
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="bold", no_wrap=True)
    grid.add_column(overflow="fold")
    status = shown_status(row, now)
    head = Text(f"{label} · {row.agent}" + (" (subagent)" if row.aid else ""), style="bold")
    head.append(f"   {status} {ago(now - row.since)}", style=STATUS_STYLE.get(status, "dim"))
    if task:
        grid.add_row("Task", task)
    if row.work and row.work != row.proj:
        grid.add_row("Working in", f"{row.work} (started in {row.proj})")
    if row.status == "working":
        grid.add_row("Doing", row.doing or Text("thinking…", style="italic"))
    if row.last:
        grid.add_row("Last done", step(row.last, row.last_ms, row.last_fail))
    grid.add_row("Steps", f"{row.tools} done, {row.failed} failed")
    if usage is not None and usage.outputs:
        window, share = usage.window(), usage.share()
        grid.add_row("Context", f"{tokens(usage.context)} of {tokens(window)} ({share:.0%})" if window
                     else f"{tokens(usage.context)} tokens (window unknown for this model)")
        grid.add_row("Written", f"{tokens(usage.output)} tokens")
    for i, (t, what, ms, failed) in enumerate(reversed(row.recent)):
        line = Text.assemble((time.strftime("%H:%M:%S", time.localtime(t)) + "  ", "dim"), step(what, ms, failed))
        line.no_wrap, line.overflow = True, "ellipsis"
        grid.add_row("Recent" if i == 0 else "", line)
    started = time.strftime("%H:%M", time.localtime(row.started)) if row.started else "?"
    grid.add_row("Session", f"{row.sid[:8]}…  folder {row.proj}, started {started}")
    return Group(head, grid)


def log_view(events, label: str, height: int) -> Group:
    """The session's latest events, newest at the bottom, as many as fit; failures in red."""
    head = Text(f"{label} · log", style="bold")
    lines = [Text(log_line(r), style="bold red" if r.get("fail") else "", no_wrap=True, overflow="ellipsis")
             for r in list(events)[-max(height - 1, 1):]]
    return Group(head, *(lines or [Text("No events yet.", style="dim")]))


class ArmadaApp(App):
    TITLE = "Armada"
    CSS = """
    DataTable { height: 1fr; }
    #detail { height: auto; max-height: 60%; border-top: solid $accent; padding: 0 1; }
    """
    BINDINGS = [
        ("q", "quit", "Quit"),
        ("d", "toggle_detail", "Detail"),
        ("l", "toggle_log", "Log"),
        ("h", "toggle_finished", "Finished"),
        ("p", "next_project", "Project"),
        ("a", "all_projects", "All"),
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
        self.selected: str | None = None  # row key, "<session>/<agent id>", kept across refreshes
        self.show_detail, self.show_log, self.width = True, False, 0
        self.events: dict[str, deque] = {}  # session -> its latest events, for the log view
        self.shown: dict[str, tuple[Row, str]] = {}  # row key -> (row, session label) as last drawn

    def compose(self) -> ComposeResult:
        yield Header()
        yield DataTable(cursor_type="row", zebra_stripes=True)
        yield Static(id="detail")
        yield Footer()

    def on_mount(self) -> None:
        self.refresh_rows()
        self.set_interval(1.0, self.refresh_rows)

    def on_resize(self) -> None:
        if self.width:  # only once the board has been drawn
            self.refresh_rows()

    def refresh_rows(self) -> None:
        for r in self.tail.read():
            self.state.apply(r)
            self.events.setdefault(r["sid"], deque(maxlen=LOG_LINES)).append(r)
        mark_finished(self.state, self.transcripts)
        now = time.time()
        labels = label_sessions(self.state.sessions())
        self.check_alerts(labels, now)
        table = self.query_one(DataTable)
        wide = activity_width(self.size.width)
        if wide != self.width:  # first draw, or the terminal was resized
            table.clear(columns=True)
            for name, w in COLUMNS:
                table.add_column(name, width=w)
            table.add_column("Activity", width=wide)
            self.width = wide
        keep = self.selected
        table.clear()
        self.shown, last_sid = {}, None
        for row in self.state.rows(self.project, self.hide_finished, now):
            key, label = f"{row.sid}/{row.aid}", labels.get(row.sid, row.proj)
            status = shown_status(row, now)
            table.add_row(
                session_cell(label, row.work) if row.sid != last_sid else Text(""),
                fit(("↳ " if row.aid else "") + row.agent, 12),
                Text(status, style=STATUS_STYLE.get(status, "dim")),
                ago(now - row.since),
                context_cell(self.transcripts.get(row.sid, row.aid)),
                fit(activity(row), wide),
                key=key,
            )
            self.shown[key], last_sid = (row, label), row.sid
        if keep in self.shown:
            table.move_cursor(row=table.get_row_index(keep), animate=False)
        self.selected = keep if keep in self.shown else None
        self.show_selected(now)
        self.sub_title = " · ".join(filter(None, [
            usage.current(now), self.project or "all projects", "hiding finished" if self.hide_finished else "", self.alert_note()]))

    def on_data_table_row_highlighted(self, event: DataTable.RowHighlighted) -> None:
        if event.row_key.value in self.shown:
            self.selected = event.row_key.value
            self.show_selected(time.time())

    def on_data_table_row_selected(self, event: DataTable.RowSelected) -> None:
        self.action_toggle_detail()  # Enter

    def show_selected(self, now: float) -> None:
        try:
            panel = self.query_one("#detail", Static)
        except NoMatches:  # a late cursor message while the board closes
            return
        picked = self.shown.get(self.selected or "") or next(iter(self.shown.values()), None)
        panel.display = self.show_detail and picked is not None
        if panel.display and self.show_log:
            row, label = picked
            panel.update(log_view(self.events.get(row.sid, ()), label, int(self.size.height * 0.6) - 1))
        elif panel.display:
            row, label = picked
            panel.update(detail(row, label, self.transcripts.get(row.sid, row.aid),
                                self.transcripts.task(row.sid, row.aid), now))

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

    def action_toggle_detail(self) -> None:
        self.show_detail = not self.show_detail
        self.show_selected(time.time())

    def action_toggle_log(self) -> None:
        """Switch the panel between the detail and the selected session's log, showing it if hidden."""
        self.show_log = not self.show_log or not self.show_detail
        self.show_detail = True
        self.show_selected(time.time())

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
