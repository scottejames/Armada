import asyncio
import json
import time

import pytest
from textual.widgets import DataTable

from armada import board as board_module
from armada.board import ArmadaApp
from armada.cli import parse, parse_since


def test_parse_since():
    assert [parse_since(s) for s in ("45s", "30m", "2h", "1d")] == [45, 1800, 7200, 86400]
    with pytest.raises(Exception):
        parse_since("soon")


def test_commands():
    assert parse([]).cmd == "board" and parse([]).project is None
    assert parse(["FamilyBrain"]).project == "FamilyBrain"
    log = parse(["log", "Armada", "--since", "1h"])
    assert (log.cmd, log.project, log.since) == ("log", "Armada", 3600)
    assert parse(["sessions"]).cmd == "sessions"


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
            assert ["Drawer", "  ↳ builder", "working", "Bash npm test"] in [r[:4] for r in rows]
            assert not any("reviewer" in r[1] for r in rows)  # finished: hidden by default
            assert any(r[0] == "Armada" and r[2] == "waiting" for r in rows)
            await pilot.press("h")
            assert any("reviewer" in r[1] for r in cells(app))
            await pilot.press("p")  # first project alphabetically: Armada
            assert {r[0] for r in cells(app)} == {"Armada"}
            await pilot.press("a")
            assert {r[0] for r in cells(app)} == {"Armada", "Drawer"}

    asyncio.run(run())


def test_alerts_command():
    args = parse(["alerts", "--wait", "10m", "--dry-run"])
    assert (args.cmd, args.wait, args.dry_run) == ("alerts", 600, True)
    default = parse(["alerts"])
    assert (default.wait, default.dry_run) == (300, False)


def test_sessions_list_shows_a_silent_session_as_quiet(tmp_path, monkeypatch, capsys):
    from armada import cli

    monkeypatch.setattr(cli, "LOG_DIR", tmp_path)
    with open(tmp_path / "s1.jsonl", "w") as f:
        f.write(json.dumps({"t": time.time() - 3600, "ev": "UserPromptSubmit", "sid": "s1", "proj": "Drawer",
                            "agent": "main"}) + "\n")
    cli.list_sessions(12 * 3600)
    assert capsys.readouterr().out.split()[:2] == ["Drawer", "quiet"]
