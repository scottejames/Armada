import json

from armada.store import Board, Tail, ago, label_sessions, log_line, shown_status


def ev(t, ev, sid="s1", proj="Drawer", agent="main", **kw):
    return {"t": t, "ev": ev, "sid": sid, "proj": proj, "agent": agent, **kw}


def rows_by_agent(board):
    return {r.agent: r for r in board.rows()}


def test_prompt_then_tool_then_result():
    b = Board()
    b.apply(ev(0, "SessionStart"))
    b.apply(ev(1, "UserPromptSubmit"))
    b.apply(ev(2, "PreToolUse", tool="Bash", tid="t1", what="npm test"))
    r = rows_by_agent(b)["main"]
    assert (r.status, r.doing, r.since) == ("working", "Bash npm test", 2)
    b.apply(ev(5, "PostToolUse", tool="Bash", tid="t1", what="npm test", ms=2900))
    r = rows_by_agent(b)["main"]
    assert r.status == "working" and r.doing == ""
    assert (r.last, r.last_ms, r.tools) == ("Bash npm test", 2900, 1)


def test_stop_means_waiting_for_you():
    b = Board()
    b.apply(ev(1, "UserPromptSubmit"))
    b.apply(ev(9, "Stop"))
    r = rows_by_agent(b)["main"]
    assert (r.status, r.since) == ("waiting", 9)


def test_subagent_gets_its_own_row_and_finishes():
    b = Board()
    b.apply(ev(1, "SubagentStart", agent="builder", aid="a1"))
    b.apply(ev(2, "PreToolUse", agent="builder", aid="a1", tool="Edit", tid="t1", what="~/x.ts"))
    rows = rows_by_agent(b)
    assert rows["builder"].doing == "Edit ~/x.ts"
    assert "main" not in rows  # a subagent's tools don't land on the main row
    b.apply(ev(3, "PostToolUse", agent="builder", aid="a1", tool="Edit", tid="t1", what="~/x.ts", ms=40))
    b.apply(ev(4, "SubagentStop", agent="builder", aid="a1"))
    assert rows_by_agent(b)["builder"].status == "done"


def test_two_subagents_of_one_type_are_two_rows():
    b = Board()
    b.apply(ev(1, "SubagentStart", agent="reviewer", aid="a1"))
    b.apply(ev(1, "SubagentStart", agent="reviewer", aid="a2"))
    assert len(b.rows()) == 2


def test_internal_agent_stop_with_no_start_is_ignored():
    b = Board()
    b.apply(ev(1, "SubagentStop", agent="main", aid="internal"))
    assert b.rows() == []


def test_parallel_tools_show_the_newest_still_running():
    b = Board()
    b.apply(ev(1, "PreToolUse", tool="Read", tid="t1", what="a"))
    b.apply(ev(2, "PreToolUse", tool="Read", tid="t2", what="b"))
    b.apply(ev(3, "PostToolUse", tool="Read", tid="t2", what="b"))
    assert rows_by_agent(b)["main"].doing == "Read a"


def test_duration_falls_back_to_the_clock_and_failures_show():
    b = Board()
    b.apply(ev(10, "PreToolUse", tool="Bash", tid="t1", what="x"))
    b.apply(ev(13.5, "PostToolUseFailure", tool="Bash", tid="t1", what="x", fail=True))
    r = rows_by_agent(b)["main"]
    assert r.last_ms == 3500 and r.last_fail


def test_session_end_ends_every_row():
    b = Board()
    b.apply(ev(1, "SubagentStart", agent="builder", aid="a1"))
    b.apply(ev(2, "UserPromptSubmit"))
    b.apply(ev(3, "SessionEnd"))
    assert {r.status for r in b.rows()} == {"ended"}


def test_rows_from_many_sessions_and_hiding_finished():
    b = Board()
    b.apply(ev(1, "UserPromptSubmit", sid="s1", proj="Drawer"))
    b.apply(ev(1, "UserPromptSubmit", sid="s2", proj="Armada"))
    b.apply(ev(2, "SubagentStart", sid="s1", agent="builder", aid="a1"))
    b.apply(ev(3, "SubagentStop", sid="s1", agent="builder", aid="a1"))
    assert len(b.rows()) == 3
    assert len(b.rows(hide_finished=True)) == 2
    assert [r.proj for r in b.rows(project="Armada")] == ["Armada"]


def test_label_adds_a_short_id_only_when_a_project_has_two_sessions():
    labels = label_sessions({"aaaa1111": "Drawer", "bbbb2222": "Drawer", "cccc3333": "Armada"})
    assert labels == {"aaaa1111": "Drawer·aaaa", "bbbb2222": "Drawer·bbbb", "cccc3333": "Armada"}


def test_ago():
    assert [ago(s) for s in (4, 59, 61, 3599, 3600, 7322)] == ["4s", "59s", "1m", "59m", "1h00", "2h02"]


def test_log_line():
    line = log_line(ev(0, "PostToolUse", agent="builder", tool="Bash", what="npm test", ms=1200), "Drawer")
    assert "Drawer" in line and "builder" in line and "Bash" in line and "npm test" in line and "1.2s" in line


def test_tail_reads_only_whole_new_lines_from_every_file(tmp_path):
    a, b = tmp_path / "a.jsonl", tmp_path / "b.jsonl"
    a.write_text(json.dumps(ev(2, "Stop", sid="a")) + "\n")
    b.write_text(json.dumps(ev(1, "Stop", sid="b")) + "\n" + '{"t": 3, "ev": "Pre')  # half-written line
    tail = Tail(tmp_path)
    assert [r["sid"] for r in tail.read()] == ["b", "a"]  # merged in time order
    with open(b, "a") as f:
        f.write('ToolUse", "sid": "b", "proj": "x", "agent": "main"}\n')
    assert [r["ev"] for r in tail.read()] == ["PreToolUse"]
    assert tail.read() == []


def test_tail_skips_bad_lines(tmp_path):
    (tmp_path / "a.jsonl").write_text("not json\n" + json.dumps(ev(1, "Stop")) + "\n")
    assert len(Tail(tmp_path).read()) == 1


def test_tail_since_skips_older_events(tmp_path):
    (tmp_path / "a.jsonl").write_text(json.dumps(ev(1, "Stop")) + "\n" + json.dumps(ev(100, "Stop")) + "\n")
    assert [r["t"] for r in Tail(tmp_path, since=50).read()] == [100]


def test_handback_marks_a_subagent_done_when_its_stop_never_comes():
    b = Board()
    b.apply(ev(1, "PreToolUse", agent="web-fetch", aid="a1", tool="WebFetch", tid="t1", what="github.com"))
    b.apply(ev(2, "PostToolUse", agent="web-fetch", aid="a1", tool="WebFetch", tid="t1", what="github.com"))
    b.apply(ev(3, "PreToolUse", agent="web-fetch", aid="a1", tool="SubagentHandback", tid="t2"))
    b.apply(ev(4, "PostToolUse", agent="web-fetch", aid="a1", tool="SubagentHandback", tid="t2"))
    r = rows_by_agent(b)["web-fetch"]
    assert (r.status, r.since, r.doing) == ("done", 4, "")
    assert r.tools == 1  # the handback is not counted as a step


def test_handback_on_the_main_row_is_an_ordinary_tool():
    b = Board()
    b.apply(ev(1, "UserPromptSubmit"))
    b.apply(ev(2, "PreToolUse", tool="SubagentHandback", tid="t1"))
    b.apply(ev(3, "PostToolUse", tool="SubagentHandback", tid="t1"))
    r = rows_by_agent(b)["main"]
    assert r.status == "working" and r.tools == 1


def test_quiet_after_30m_for_a_session_and_10m_for_a_subagent():
    b = Board()
    b.apply(ev(0, "UserPromptSubmit"))
    b.apply(ev(0, "SubagentStart", agent="builder", aid="a1"))
    rows = rows_by_agent(b)
    main, sub = rows["main"], rows["builder"]
    assert shown_status(sub, 600) == "working" and shown_status(sub, 601) == "quiet"
    assert shown_status(main, 1800) == "working" and shown_status(main, 1801) == "quiet"


def test_finished_rows_never_go_quiet():
    b = Board()
    b.apply(ev(0, "SubagentStart", agent="builder", aid="a1"))
    b.apply(ev(1, "SubagentStop", agent="builder", aid="a1"))
    b.apply(ev(2, "SessionStart", sid="s2"))
    b.apply(ev(3, "SessionEnd", sid="s2"))
    assert {shown_status(r, 1e9) for r in b.rows(now=0)} == {"done", "ended"}


def test_hiding_finished_hides_quiet_subagents_but_keeps_quiet_sessions():
    b = Board()
    b.apply(ev(0, "UserPromptSubmit"))
    b.apply(ev(0, "SubagentStart", agent="builder", aid="a1"))
    assert len(b.rows(hide_finished=True, now=601)) == 1
    assert b.rows(hide_finished=True, now=601)[0].agent == "main"
    assert len(b.rows(hide_finished=True, now=600)) == 2
    assert [r.agent for r in b.rows(hide_finished=True, now=1e6)] == ["main"]
    assert len(b.rows(now=1e6)) == 2


def test_failures_are_recorded_and_pruned_after_an_hour():
    b = Board()
    for t in (0, 10, 4000):
        b.apply(ev(t, "PreToolUse", tool="Bash", tid=f"t{t}", what="x"))
        b.apply(ev(t + 1, "PostToolUseFailure", tool="Bash", tid=f"t{t}", what="x", fail=True))
    b.apply(ev(4002, "PostToolUse", tool="Bash", tid="ok", what="x"))  # a success adds nothing
    assert rows_by_agent(b)["main"].fails == [4001]


def test_rows_keep_their_last_five_steps_failures_and_start():
    b = Board()
    for i in range(7):
        b.apply(ev(10 + i, "PreToolUse", tool="Bash", tid=f"t{i}", what=f"step {i}"))
        b.apply(ev(10.5 + i, "PostToolUseFailure" if i == 6 else "PostToolUse", tool="Bash", tid=f"t{i}",
                   what=f"step {i}", fail=i == 6))
    r = rows_by_agent(b)["main"]
    assert [s[1] for s in r.recent] == [f"Bash step {i}" for i in range(2, 7)]
    assert r.recent[-1][3] is True and (r.failed, r.started) == (1, 10)


def test_finish_marks_one_agent_done_and_leaves_ended_or_unknown_rows_alone():
    b = Board()
    b.apply(ev(1, "SubagentStart", agent="builder", aid="a1"))
    b.apply(ev(2, "PreToolUse", agent="builder", aid="a1", tool="Bash", tid="t1", what="x"))
    b.finish("s1", "a1", 5)
    r = rows_by_agent(b)["builder"]
    assert (r.status, r.since, r.doing, r.open) == ("done", 5, "", {})
    b.finish("s1", "nope", 6)  # no such row: nothing created
    assert len(b.rows()) == 1
    b.apply(ev(7, "SessionEnd"))
    b.finish("s1", "a1", 8)
    assert rows_by_agent(b)["builder"].status == "ended"


def test_step_path_finds_where_a_step_works():
    from armada.store import step_path

    assert step_path({"tool": "Edit", "what": "~/Projects/Armada/x.py"}) == "~/Projects/Armada/x.py"
    assert step_path({"tool": "Grep", "what": "def main in ~/Projects/Armada/src"}) == "~/Projects/Armada/src"
    assert step_path({"tool": "Bash", "what": "cd ~/Projects/Armada && git log"}) == "~/Projects/Armada"
    assert step_path({"tool": "Bash", "what": "cd '/srv/x'; ls"}) == "/srv/x"
    assert step_path({"tool": "Bash", "what": "git log"}) == ""
    assert step_path({"tool": "WebFetch", "what": "example.com"}) == ""


def test_work_folder_is_a_sibling_of_the_start_folder():
    from armada.store import work_folder

    start = "~/Projects/FamilyBrain"
    assert work_folder(start, "~/Projects/FamilyBrain/notes/a.md") == ""
    assert work_folder(start, "~/Projects/Armada/src/x.py") == "Armada"
    assert work_folder(start, "~/Projects/FamilyBrainOld/x") == "FamilyBrainOld"
    assert work_folder(start, "/tmp/scratch/x") is None and work_folder(start, "~/Notes/a.md") is None
    assert work_folder(start, "relative/x") is None and work_folder("", "~/Projects/Armada") is None
    assert work_folder("~/Drawer", "~/Armada/x") is None  # a folder straight under home has no siblings


def test_a_session_working_in_another_project_shows_it_and_side_trips_dont_count():
    b = Board()
    b.apply(ev(1, "UserPromptSubmit", proj="FamilyBrain", cwd="~/Projects/FamilyBrain"))
    b.apply(ev(2, "PreToolUse", proj="FamilyBrain", tool="Edit", tid="t1", what="~/Projects/Armada/src/x.py"))
    b.apply(ev(3, "PreToolUse", proj="FamilyBrain", tool="Read", tid="t2", what="/tmp/scratch/notes"))
    b.apply(ev(4, "PreToolUse", proj="FamilyBrain", agent="builder", aid="a1", tool="Bash", tid="t3",
               what="cd ~/Projects/Drawer && npm test"))
    rows = rows_by_agent(b)
    assert rows["main"].work == "Armada" and rows["builder"].work == "Drawer"
    b.apply(ev(5, "PreToolUse", proj="FamilyBrain", tool="Read", tid="t4", what="~/Projects/FamilyBrain/a.md"))
    assert rows_by_agent(b)["main"].work == ""


def test_old_logs_without_a_start_path_show_no_work_folder():
    b = Board()
    b.apply(ev(1, "UserPromptSubmit"))
    b.apply(ev(2, "PreToolUse", tool="Edit", tid="t1", what="~/Projects/Armada/x.py"))
    assert rows_by_agent(b)["main"].work == ""
