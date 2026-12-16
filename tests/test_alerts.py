import os

from armada.alerts import Alerts, Rules, send, take_lock
from armada.store import Board


def ev(t, ev, sid="s1", proj="Drawer", agent="main", **kw):
    return {"t": t, "ev": ev, "sid": sid, "proj": proj, "agent": agent, **kw}


def board(*events):
    b = Board()
    for e in events:
        b.apply(e)
    return b


LABELS = {"s1": "Drawer"}


def primed(b, now=0, rules=None):
    a = Alerts(rules)
    a.due(b, LABELS, now)
    return a


def test_first_call_only_notes_what_is_already_true():
    b = board(ev(0, "UserPromptSubmit"), ev(1, "Stop"))
    a = Alerts()
    assert a.due(b, LABELS, 1000) == []  # already waiting 16m when alerts started: no alert
    assert a.due(b, LABELS, 1100) == []


def test_waiting_alert_once_per_spell_and_again_after_the_next_turn():
    b = board(ev(0, "UserPromptSubmit"), ev(10, "Stop"))
    a = primed(b, now=10)
    assert a.due(b, LABELS, 10 + 299) == []
    assert a.due(b, LABELS, 10 + 300) == [("Claude waiting: Drawer", "Waiting for you for 5m")]
    assert a.due(b, LABELS, 10 + 600) == []  # same spell: once
    b.apply(ev(700, "UserPromptSubmit"))
    b.apply(ev(800, "Stop"))
    assert a.due(b, LABELS, 800 + 300) == [("Claude waiting: Drawer", "Waiting for you for 5m")]


def test_wait_after_is_configurable():
    b = board(ev(0, "Stop"))
    a = primed(b, rules=Rules(wait_after=60))
    assert a.due(b, LABELS, 60) == [("Claude waiting: Drawer", "Waiting for you for 1m")]


def test_no_waiting_alert_for_a_subagent():
    b = board(ev(0, "SubagentStart", agent="builder", aid="a1"), ev(1, "Stop", agent="builder", aid="a1"))
    a = primed(b)
    assert a.due(b, LABELS, 400) == []


def test_stalled_alert_names_the_session_and_fires_once():
    b = board(ev(0, "UserPromptSubmit", what="secret-ish prompt"), ev(0, "UserPromptSubmit", sid="s2", proj="Armada"))
    a = primed(b, rules=Rules(stall_after=5 * 60))
    alerts = a.due(b, {"s1": "Drawer", "s2": "Armada"}, 300)
    assert sorted(alerts) == [("Claude stalled: Armada", "No activity for 5m"), ("Claude stalled: Drawer", "No activity for 5m")]
    assert all("secret" not in t + m for t, m in alerts)  # names only
    assert a.due(b, {"s1": "Drawer", "s2": "Armada"}, 400) == []


def test_a_running_tool_or_subagent_is_not_a_stall():
    # the main row sits on one long step (a 20-minute build, or a subagent doing the work): no alert
    b = board(ev(0, "UserPromptSubmit"), ev(1, "PreToolUse", tool="Agent", tid="t1", what="builder: build"))
    a = primed(b)
    assert a.due(b, LABELS, 20 * 60) == []


def test_subagents_never_get_a_stall_alert():
    b = board(ev(0, "SubagentStart", agent="builder", aid="a1"))
    a = primed(b, rules=Rules(stall_after=60))
    assert a.due(b, LABELS, 5 * 60) == []


def test_a_long_wait_setting_still_alerts_after_the_session_shows_quiet():
    b = board(ev(0, "UserPromptSubmit"), ev(1, "Stop"))
    a = primed(b, now=1, rules=Rules(wait_after=45 * 60))
    assert a.due(b, LABELS, 1 + 45 * 60) == [("Claude waiting: Drawer", "Waiting for you for 45m")]


def test_old_alert_records_are_forgotten():
    b = board(ev(0, "UserPromptSubmit"), ev(1, "Stop"))
    a = primed(b, now=1)
    a.due(b, LABELS, 400)
    b.apply(ev(500, "UserPromptSubmit"))
    a.due(b, LABELS, 2 * 86400)
    assert all(2 * 86400 - t < 86400 for t in a.sent.values())


def test_main_session_stalls_after_15m_by_default():
    b = board(ev(0, "UserPromptSubmit"))
    a = primed(b)
    assert a.due(b, LABELS, 899) == []
    assert a.due(b, LABELS, 900) == [("Claude stalled: Drawer", "No activity for 15m")]


def fail(t, tid):
    return [ev(t, "PreToolUse", tool="Bash", tid=tid, what="x"),
            ev(t, "PostToolUseFailure", tool="Bash", tid=tid, what="x", fail=True)]


def test_failure_burst_alerts_with_a_cooldown():
    b = board(ev(0, "UserPromptSubmit"))
    a = primed(b)
    for e in fail(10, "t1") + fail(20, "t2"):
        b.apply(e)
    assert a.due(b, LABELS, 30) == []  # two is not a burst
    for e in fail(30, "t3"):
        b.apply(e)
    assert a.due(b, LABELS, 31) == [("Claude failing: Drawer", "3 failed steps in 5m")]
    for e in fail(40, "t4"):
        b.apply(e)
    assert a.due(b, LABELS, 41) == []  # cooldown
    for t in (2000, 2010, 2020):
        for e in fail(t, f"u{t}"):
            b.apply(e)
    assert a.due(b, LABELS, 2021) == [("Claude failing: Drawer", "3 failed steps in 5m")]


def test_old_failures_are_not_a_burst():
    b = board(ev(0, "UserPromptSubmit"))
    a = primed(b)
    for t in (0, 100, 400):
        for e in fail(t, f"t{t}"):
            b.apply(e)
    assert a.due(b, LABELS, 401) == []  # the first is outside the 5-minute window


def test_nothing_for_finished_or_ended_rows():
    b = board(ev(0, "SubagentStart", agent="builder", aid="a1"), ev(1, "SubagentStop", agent="builder", aid="a1"),
              ev(0, "UserPromptSubmit", sid="s2"), ev(1, "Stop", sid="s2"), ev(2, "SessionEnd", sid="s2"))
    a = primed(b)
    assert a.due(b, LABELS, 5000) == []


def script(tmp_path, code):
    path = tmp_path / "fake-notify"
    path.write_text(f"#!/bin/sh\nexit {code}\n")
    os.chmod(path, 0o755)
    return str(path)


def test_send_reports_success_and_failure_and_never_raises(tmp_path):
    assert send("t", "m", script(tmp_path, 0)) is True
    assert send("t", "m", script(tmp_path, 1)) is False
    assert send("t", "m", str(tmp_path / "missing")) is False
    assert send("t", "m", "armada-no-such-command") is False


def test_watching_lists_sessions_and_marks_a_wait_that_was_already_true_at_start():
    b = board(ev(0, "UserPromptSubmit"), ev(10, "Stop"),
              ev(0, "UserPromptSubmit", sid="s2", proj="Armada"), ev(890, "Stop", sid="s2", proj="Armada"),
              ev(1, "SubagentStart", agent="builder", aid="a1"))
    labels = {"s1": "Drawer", "s2": "Armada"}
    a = Alerts()
    a.due(b, labels, 900)  # Drawer has waited 14m already; Armada only 10s
    lines = a.watching(b, labels, 900)
    assert len(lines) == 2  # sessions only, not the subagent
    drawer = next(line for line in lines if line.startswith("Drawer"))
    armada = next(line for line in lines if line.startswith("Armada"))
    assert "waiting 14m" in drawer and "no alert until the next one" in drawer
    assert "waiting 10s" in armada and "no alert" not in armada  # this one will still alert at 5m
    assert a.due(b, labels, 890 + 300) == [("Claude waiting: Armada", "Waiting for you for 5m")]


def test_only_one_armada_holds_the_send_lock(tmp_path):
    first = take_lock(tmp_path)
    assert first is not None
    assert take_lock(tmp_path) is None  # a second board or armada alerts: not while the first holds it
    first.close()
    again = take_lock(tmp_path)
    assert again is not None
    again.close()
