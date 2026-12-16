import json

from rich.console import Console

from armada.board import activity, context_cell, detail
from armada.store import Row
from armada.transcripts import Transcripts, Usage, apply_line, tokens


def response(mid, inp, cache_read, out, model="claude-opus-5-5", text="SECRET reply text"):
    return json.dumps({"type": "assistant", "message": {
        "id": mid, "model": model, "content": [{"type": "text", "text": text}],
        "usage": {"input_tokens": inp, "cache_creation_input_tokens": 100, "cache_read_input_tokens": cache_read,
                  "output_tokens": out}}}) + "\n"


def prompt(text="SECRET prompt"):
    return json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"


def session_file(root, sid="s1", folder="-home-x-Drawer"):
    path = root / "projects" / folder / f"{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def test_context_is_the_latest_response_and_output_counts_each_response_once(tmp_path):
    path = session_file(tmp_path)
    # one response split over two lines (same id, same usage), then a second response
    path.write_text(prompt() + response("m1", 5, 1000, 300) + response("m1", 5, 1000, 300) + response("m2", 3, 5000, 200))
    u = Transcripts(tmp_path).get("s1")
    assert (u.model, u.context, u.output) == ("claude-opus-5-5", 3 + 100 + 5000, 500)
    assert u.share() == 5103 / 1_000_000


def test_reads_only_whole_new_lines_as_the_transcript_grows(tmp_path):
    path = session_file(tmp_path)
    line = response("m2", 1, 2000, 50)
    path.write_text(response("m1", 1, 1000, 10) + line[:30])  # second response half-written
    t = Transcripts(tmp_path)
    assert t.get("s1").output == 10
    with open(path, "a") as f:
        f.write(line[30:])
    u = t.get("s1")
    assert (u.output, u.context) == (60, 2101)


def test_subagent_has_its_own_transcript(tmp_path):
    main = session_file(tmp_path)
    main.write_text(response("m1", 1, 1000, 10))
    sub = main.parent / "s1" / "subagents" / "agent-a1.jsonl"
    sub.parent.mkdir(parents=True)
    sub.write_text(response("x1", 1, 40_000, 700))
    t = Transcripts(tmp_path)
    assert t.get("s1", "a1").context == 40_101 and t.get("s1").context == 1101


def test_no_transcript_yet_or_an_odd_id_gives_none_and_is_found_later(tmp_path):
    t = Transcripts(tmp_path)
    assert t.get("s1") is None
    assert t.get("../etc", "") is None and t.get("s1", "../x") is None
    session_file(tmp_path).write_text(response("m1", 1, 1, 1))
    assert t.get("s1").output == 1


def test_counts_only_never_text():
    u = Usage()
    apply_line(u, response("m1", 1, 1, 1).encode())
    apply_line(u, prompt().encode())
    apply_line(u, b"not json")
    assert "SECRET" not in repr(u)


def test_window_known_by_model_or_set_by_hand(monkeypatch):
    u = Usage(model="some-other-model", context=50_000, outputs={"m": 1})
    assert u.share() is None
    monkeypatch.setenv("ARMADA_CONTEXT_LIMIT", "200000")
    assert u.share() == 0.25
    monkeypatch.setenv("ARMADA_CONTEXT_LIMIT", "lots")
    assert u.share() is None


def test_tokens():
    assert [tokens(n) for n in (0, 999, 1234, 9999, 143_456, 1_200_000)] == ["0", "999", "1.2k", "10.0k", "143k", "1.2M"]
    assert tokens(1_000_000) == "1M"


def test_context_cell_is_a_percentage_coloured_as_it_fills_or_else_tokens():
    cell = lambda ctx: context_cell(Usage(model="claude-opus-5-5", context=ctx, outputs={"m": 1}))
    assert (str(cell(153_000)), cell(153_000).style) == ("15%", "")
    assert cell(700_000).style == "yellow" and cell(900_000).style == "bold red"
    assert str(context_cell(Usage(model="other", context=5000, outputs={"m": 1}))) == "5.0k"
    assert str(context_cell(None)) == str(context_cell(Usage())) == ""


def test_activity_is_the_step_now_or_the_last_one_done():
    row = Row("s1", "Drawer", "main", status="working", doing="Bash npm test")
    assert str(activity(row)) == "Bash npm test"
    row.doing = ""
    assert str(activity(row)) == "thinking…"
    row.status, row.last, row.last_ms = "waiting", "Edit ~/x.ts", 40
    assert str(activity(row)) == "✓ Edit ~/x.ts  0.0s"
    row.last_fail = True
    assert str(activity(row)) == "✗ Edit ~/x.ts failed"


def test_subagent_task_comes_from_its_meta_file(tmp_path):
    main = session_file(tmp_path)
    main.write_text("")
    sub = main.parent / "s1" / "subagents" / "agent-a1.jsonl"
    sub.parent.mkdir(parents=True)
    sub.write_text(response("x1", 1, 1, 1))
    t = Transcripts(tmp_path)
    assert t.task("s1", "a1") == ""  # no meta file yet
    (sub.parent / "agent-a1.meta.json").write_text(json.dumps({"description": "Write tests", "finished": False}))
    assert t.task("s1", "a1") == "Write tests" and t.task("s1", "") == ""


def test_detail_lays_out_the_row_as_labelled_lines():
    row = Row("s1abcdef99", "Drawer", "builder", aid="a1", status="working", doing="Bash npm test",
              tools=3, failed=1, started=0, since=0, seen=0)
    row.recent.extend([(0, "Read a", 10, False), (1, "Bash b", None, True)])
    usage = Usage(model="claude-opus-5-5", context=190_000, outputs={"m": 59_000})
    console = Console(width=80, record=True)
    console.print(detail(row, "Drawer", usage, "Write tests", now=12))
    text = " ".join(console.export_text().split())  # compare words, not column spacing
    for expected in ("Drawer · builder (subagent) working 12s", "Task Write tests", "Doing Bash npm test",
                     "Steps 3 done, 1 failed", "Context 190k of 1M (19%)", "Written 59k tokens",
                     "Session s1abcdef… folder Drawer"):
        assert expected in text
    assert text.index("✗ Bash b") < text.index("✓ Read a")  # newest first


def subagent_files(root, finished=None):
    main = session_file(root)
    main.write_text("")
    sub = main.parent / "s1" / "subagents" / "agent-a1.jsonl"
    sub.parent.mkdir(parents=True, exist_ok=True)
    sub.write_text("")
    meta = {"description": "Write tests"} | ({} if finished is None else {"finished": finished})
    (sub.parent / "agent-a1.meta.json").write_text(json.dumps(meta))


def test_finished_only_when_the_meta_file_says_true(tmp_path):
    t = Transcripts(tmp_path)
    assert t.finished("s1", "a1") is None  # no files at all
    subagent_files(tmp_path)  # older meta files have no flag
    assert t.finished("s1", "a1") is None
    subagent_files(tmp_path, finished=False)
    assert t.finished("s1", "a1") is None
    subagent_files(tmp_path, finished=True)
    assert t.finished("s1", "a1") > 0 and t.finished("s1", "") is None


def test_a_subagent_marked_finished_is_done_on_the_board(tmp_path):
    from armada.store import Board
    from armada.transcripts import mark_finished

    b = Board()
    b.apply({"t": 1, "ev": "UserPromptSubmit", "sid": "s1", "proj": "Drawer", "agent": "main"})
    b.apply({"t": 2, "ev": "PreToolUse", "sid": "s1", "proj": "Drawer", "agent": "builder", "aid": "a1",
             "tool": "Bash", "tid": "t1", "what": "npm test"})  # no SubagentStop, no handback
    t = Transcripts(tmp_path)
    subagent_files(tmp_path, finished=False)
    mark_finished(b, t)
    assert {r.agent: r.status for r in b.rows()} == {"main": "working", "builder": "working"}
    subagent_files(tmp_path, finished=True)
    mark_finished(b, t)
    assert {r.agent: r.status for r in b.rows()} == {"main": "working", "builder": "done"}
    assert [r.agent for r in b.rows(hide_finished=True)] == ["main"]


def test_session_cell_shows_where_it_started_and_where_it_works():
    from armada.board import session_cell

    assert str(session_cell("FamilyBrain", "Armada")) == "Fami…→Armada"
    assert str(session_cell("Armada", "")) == "Armada" and str(session_cell("Armada", "Armada")) == "Armada"
    assert len(str(session_cell("FamilyBrain", "AVeryLongProjectName"))) == 12


def test_detail_says_where_a_session_is_working():
    row = Row("s1", "FamilyBrain", "main", status="working", work="Armada")
    console = Console(width=80, record=True)
    console.print(detail(row, "FamilyBrain", None, "", now=1))
    assert "Working in Armada (started in FamilyBrain)" in " ".join(console.export_text().split())
