import asyncio
import io
import json
import time

import pytest
from textual.widgets import DataTable

from armada import board as board_module
from armada.board import ArmadaApp
from armada.cli import parse


def test_commands():
    assert parse([]).cmd == "board" and parse([]).project is None
    assert parse(["FamilyBrain"]).project == "FamilyBrain"
    assert parse(["sessions", "--json"]).cmd == "sessions"
    assert parse(["install"]).cmd == "install" and parse(["uninstall"]).cmd == "uninstall"


def test_log_alerts_and_plain_sessions_are_gone_into_the_board():
    assert parse(["log"]).project == "log"  # no longer a command: read as a project name for the board
    assert parse(["alerts"]).project == "alerts"
    with pytest.raises(SystemExit):
        parse(["sessions"])  # only the JSON form is left, for the panel


@pytest.fixture(autouse=True)
def no_real_alerts(monkeypatch):
    """The board sends alerts by default: record them here instead of reaching a phone."""
    sent = []
    monkeypatch.setattr(board_module, "NOTIFY", "true")  # a command that exists everywhere
    monkeypatch.setattr(board_module, "send", lambda title, message: sent.append((title, message)) or True)
    return sent


@pytest.fixture(autouse=True)
def no_real_transcripts(monkeypatch, tmp_path):
    """The board reads Claude Code's transcripts: point it at an empty folder."""
    from armada.transcripts import Transcripts

    monkeypatch.setattr(board_module, "Transcripts", lambda: Transcripts(tmp_path / "claude"))


@pytest.fixture(autouse=True)
def usage_file(monkeypatch, tmp_path):
    """The board and the panel's JSON read plan usage from a file: point them at one in the test folder."""
    from armada import usage

    path = tmp_path / "usage.json"
    monkeypatch.setattr(usage, "USAGE_FILE", path)
    return path


def write_events(folder, *events):
    now = time.time()
    for sid, ev, extra in events:
        with open(folder / f"{sid}.jsonl", "a") as f:
            f.write(json.dumps({"t": now, "ev": ev, "sid": sid, "proj": extra.pop("proj", "Drawer"),
                                "agent": "main", **extra}) + "\n")


def cells(app):
    table = app.query_one(DataTable)
    return [[str(c) for c in table.get_row_at(i)] for i in range(table.row_count)]


def test_board_shows_sessions_agents_and_hides_finished(tmp_path, monkeypatch):
    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    write_events(
        tmp_path,
        ("s1", "UserPromptSubmit", {}),
        ("s1", "SubagentStart", {"agent": "builder", "aid": "a1"}),
        ("s1", "PreToolUse", {"agent": "builder", "aid": "a1", "tool": "Bash", "tid": "t1", "what": "npm test"}),
        ("s1", "SubagentStart", {"agent": "reviewer", "aid": "a2"}),
        ("s1", "SubagentStop", {"agent": "reviewer", "aid": "a2"}),
        ("s2", "Stop", {"proj": "Armada"}),
    )

    async def run():
        app = ArmadaApp()
        async with app.run_test() as pilot:
            rows = cells(app)
            assert ["", "↳ builder", "working"] in [r[:3] for r in rows]  # session named once, on its first row
            assert any(r[1] == "↳ builder" and r[-1] == "Bash npm test" for r in rows)
            assert not any("reviewer" in r[1] for r in rows)  # finished: hidden by default
            assert any(r[0] == "Armada" and r[2] == "waiting" for r in rows)
            await pilot.press("h")
            assert any("reviewer" in r[1] for r in cells(app))
            await pilot.press("p")  # first project alphabetically: Armada
            assert {r[0] for r in cells(app)} == {"Armada"}
            await pilot.press("a")
            assert {r[0] for r in cells(app)} == {"Armada", "Drawer", ""}

    asyncio.run(run())


def test_sessions_json_shows_a_silent_session_as_quiet(tmp_path, monkeypatch, capsys):
    from armada import cli

    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    with open(tmp_path / "s1.jsonl", "w") as f:
        f.write(json.dumps({"t": time.time() - 3600, "ev": "UserPromptSubmit", "sid": "s1", "proj": "Drawer",
                            "agent": "main"}) + "\n")
    cli.sessions_json()
    assert [(r["session"], r["status"]) for r in json.loads(capsys.readouterr().out)["agents"]] == [("Drawer", "quiet")]


def test_no_alerts_flag():
    assert parse([]).alerts is True
    assert parse(["--no-alerts"]).alerts is False
    assert parse(["Drawer", "--no-alerts"]).project == "Drawer"


def run_board(app, check):
    async def run():
        async with app.run_test() as pilot:
            await check(app, pilot)

    asyncio.run(run())


def test_board_sends_a_new_alert_and_shows_it(tmp_path, monkeypatch, no_real_alerts):
    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    write_events(tmp_path, ("s1", "UserPromptSubmit", {}), ("s1", "Stop", {}))

    async def check(app, pilot):
        app.alerts.rules.wait_after = 0
        assert no_real_alerts == []  # already waiting when the board opened: no alert for this wait
        assert "alerts on" in app.sub_title
        write_events(tmp_path, ("s1", "UserPromptSubmit", {}), ("s1", "Stop", {}))
        app.refresh_rows()
        await app.workers.wait_for_complete()
        assert no_real_alerts == [("Claude waiting: Drawer", "Waiting for you for 0s")]
        app.refresh_rows()
        assert "last: " in app.sub_title and "Claude waiting: Drawer" in app.sub_title

    run_board(ArmadaApp(), check)


def test_board_leaves_alerts_to_the_armada_holding_the_lock(tmp_path, monkeypatch, no_real_alerts):
    from armada.alerts import take_lock

    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    other = take_lock(tmp_path)  # another armada is already sending
    write_events(tmp_path, ("s1", "UserPromptSubmit", {}))

    async def check(app, pilot):
        app.alerts.rules.wait_after = 0
        assert "alerts sent by another armada" in app.sub_title
        write_events(tmp_path, ("s1", "Stop", {}))
        app.refresh_rows()
        await app.workers.wait_for_complete()
        assert no_real_alerts == []
        other.close()  # the other armada stops: this one takes over
        app.refresh_rows()
        assert "alerts on" in app.sub_title

    run_board(ArmadaApp(), check)


def test_board_with_alerts_off_or_no_notify(tmp_path, monkeypatch):
    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)

    async def off(app, pilot):
        assert "alerts off" in app.sub_title
        assert not (tmp_path / "alerts.lock").exists()

    run_board(ArmadaApp(alerts=False), off)
    monkeypatch.setattr(board_module, "NOTIFY", "no-such-command-armada")

    async def missing(app, pilot):
        assert "alerts: no no-such-command-armada command" in app.sub_title
        assert len(cells(app)) == 0  # the board still works

    run_board(ArmadaApp(), missing)


def test_board_shows_context_and_output_tokens(tmp_path, monkeypatch):
    from test_transcripts import response, session_file

    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    write_events(tmp_path, ("s1", "UserPromptSubmit", {}))
    session_file(tmp_path / "claude").write_text(response("m1", 2, 150_000, 4_200))

    async def check(app, pilot):
        assert cells(app)[0][4] == "15%"

    run_board(ArmadaApp(), check)


def test_board_fits_80_columns_and_cuts_long_steps(tmp_path, monkeypatch):
    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    write_events(tmp_path, ("s1", "PreToolUse", {"proj": "AVeryLongProjectName", "tool": "Bash", "tid": "t1",
                                                 "what": "cd /tmp/somewhere/very/long && " + "x" * 90}))

    async def run():
        app = ArmadaApp()
        async with app.run_test(size=(80, 30)):
            table = app.query_one(DataTable)
            assert table.virtual_size.width <= 80  # nothing off the right edge
            row = cells(app)[0]
            assert row[0] == "AVeryLongPr…" and row[-1].endswith("…")
        async with ArmadaApp().run_test(size=(120, 30)) as pilot:  # a wider terminal shows more activity
            assert len(cells(pilot.app)[0][-1]) > len(row[-1])

    asyncio.run(run())


def test_detail_panel_follows_the_selected_row_and_toggles(tmp_path, monkeypatch):
    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    write_events(tmp_path, ("s1", "UserPromptSubmit", {}),
                 ("s1", "SubagentStart", {"agent": "builder", "aid": "a1"}),
                 ("s1", "PreToolUse", {"agent": "builder", "aid": "a1", "tool": "Bash", "tid": "t1", "what": "npm test"}))

    async def check(app, pilot):
        panel = app.query_one("#detail")
        assert panel.display and app.shown  # first row shown before anything is picked
        await pilot.press("down")
        assert app.selected.endswith("/a1")
        app.refresh_rows()  # the board redraws every second: the selection stays
        assert app.selected.endswith("/a1") and app.query_one(DataTable).cursor_row == 1
        await pilot.press("d")
        assert not panel.display
        await pilot.press("enter")
        assert panel.display

    run_board(ArmadaApp(), check)


def test_sessions_json_gives_each_running_agent_as_the_board_writes_it(tmp_path, monkeypatch, capsys):
    from armada import cli

    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    write_events(tmp_path,
                 ("s1", "UserPromptSubmit", {"proj": "FamilyBrain", "cwd": "~/Projects/FamilyBrain"}),
                 ("s1", "PreToolUse", {"proj": "FamilyBrain", "tool": "Edit", "tid": "t1",
                                       "what": "~/Projects/Armada/x.py"}),
                 ("s1", "PreToolUse", {"proj": "FamilyBrain", "agent": "household", "aid": "a1", "tool": "Bash",
                                       "tid": "t2", "what": "ls"}))
    cli.sessions_json()
    got = json.loads(capsys.readouterr().out)
    assert got["usage"] == ""  # no figures saved yet
    rows = got["agents"]
    assert rows[0] == {"session": "FamilyBrain→Armada", "agent": "main", "subagent": False, "status": "working",
                       "for": "0s", "ctx": "", "activity": "Edit ~/Projects/Armada/x.py"}
    assert (rows[1]["agent"], rows[1]["subagent"], rows[1]["activity"]) == ("household", True, "Bash ls")


def test_log_view_shows_the_selected_rows_session_only(tmp_path, monkeypatch):
    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    write_events(tmp_path,
                 ("s1", "UserPromptSubmit", {}),
                 ("s1", "PostToolUseFailure", {"tool": "Bash", "what": "npm test", "fail": True}),
                 ("s2", "PreToolUse", {"proj": "Armada", "tool": "Read", "tid": "t1", "what": "notes.md"}))

    async def check(app, pilot):
        panel = app.query_one("#detail")
        await pilot.press("l")
        text = panel_text(app)
        assert "Armada · log" in text and "Read notes.md" in text  # first row: Armada
        assert "npm test" not in text  # Drawer's events stay out
        await pilot.press("down")
        text = panel_text(app)
        assert "Drawer · log" in text and "Bash npm test FAILED" in text and "notes.md" not in text
        await pilot.press("l")
        assert "Steps" in panel_text(app)  # back to the detail
        await pilot.press("d", "l")  # hidden, then l shows the log
        assert panel.display and "· log" in panel_text(app)

    run_board(ArmadaApp(), check)


def panel_text(app):
    from rich.console import Console

    console = Console(width=200, record=True, file=io.StringIO())
    console.print(app.query_one("#detail").content)
    return console.export_text()


def test_board_and_panel_json_show_plan_usage(tmp_path, monkeypatch, capsys, usage_file):
    from armada import cli

    monkeypatch.setattr(board_module, "LOG_DIR", tmp_path)
    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    now = time.time()
    usage_file.write_text(json.dumps({"saved_at": now, "five_hour": {"used_percentage": 23.5, "resets_at": now + 3600},
                                      "seven_day": {"used_percentage": 41.2, "resets_at": now + 86400}}))
    cli.sessions_json()
    assert json.loads(capsys.readouterr().out) == {"agents": [], "usage": "Session 24% · Week 41%"}

    async def check(app, pilot):
        assert app.sub_title.startswith("Session 24% · Week 41% · all projects")

    run_board(ArmadaApp(), check)
