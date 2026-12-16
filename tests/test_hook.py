import json
import os
import time

from armada import hook

SECRET = "SECRET-WORDS-7f3a"


def payload(**extra):
    base = {
        "session_id": "s1",
        "cwd": "/home/sam/Projects/Drawer",
        "hook_event_name": "PreToolUse",
        "transcript_path": "/home/sam/.claude/projects/x.jsonl",
    }
    base.update(extra)
    return base


def test_tool_event_becomes_a_record():
    r = hook.to_record(
        payload(tool_name="Read", tool_use_id="t1", tool_input={"file_path": "/etc/hosts"}),
        now=1000.0,
    )
    assert r == {
        "t": 1000.0,
        "ev": "PreToolUse",
        "sid": "s1",
        "proj": "Drawer",
        "agent": "main",
        "tool": "Read",
        "tid": "t1",
        "what": "/etc/hosts",
    }


def test_subagent_fields_and_duration_are_kept():
    r = hook.to_record(
        payload(
            hook_event_name="PostToolUse",
            agent_id="a9",
            agent_type="builder",
            tool_name="Bash",
            tool_use_id="t2",
            duration_ms=1234,
            tool_input={"command": "npm test"},
        ),
        now=1.0,
    )
    assert r["agent"] == "builder"
    assert r["aid"] == "a9"
    assert r["ms"] == 1234
    assert r["what"] == "npm test"


def test_failure_is_flagged_without_its_error_text():
    r = hook.to_record(
        payload(hook_event_name="PostToolUseFailure", tool_name="Bash", error=SECRET, tool_input={"command": "ls"}),
        now=1.0,
    )
    assert r["fail"] is True
    assert SECRET not in json.dumps(r)


def test_home_is_shortened_in_paths(monkeypatch):
    monkeypatch.setenv("HOME", "/home/sam")
    r = hook.to_record(payload(tool_name="Edit", tool_input={"file_path": "/home/sam/notes.md"}), now=1.0)
    assert r["what"] == "~/notes.md"


def test_command_summary_is_first_line_and_capped():
    cmd = "echo " + "x" * 300 + "\nsecond line"
    r = hook.to_record(payload(tool_name="Bash", tool_input={"command": cmd}), now=1.0)
    assert "\n" not in r["what"]
    assert len(r["what"]) <= hook.MAX_WHAT


def test_agent_tool_names_the_subagent_but_not_its_prompt():
    r = hook.to_record(
        payload(tool_name="Agent", tool_input={"subagent_type": "reviewer", "description": "Review PR", "prompt": SECRET}),
        now=1.0,
    )
    assert r["what"] == "reviewer: Review PR"
    assert SECRET not in json.dumps(r)


def test_no_tool_ever_leaks_contents():
    # Every field a tool might carry content in holds the secret; only names and paths may come through.
    content_fields = {
        "content": SECRET, "new_string": SECRET, "old_string": SECRET, "prompt": SECRET,
        "query": SECRET, "message": SECRET, "body": SECRET, "text": SECRET, "edits": [SECRET],
    }
    for tool in ["Read", "Write", "Edit", "Bash", "Grep", "Glob", "Agent", "WebFetch", "WebSearch",
                 "Skill", "NotebookEdit", "TodoWrite", "mcp__x__send", "SomethingNew"]:
        for ev in ["PreToolUse", "PostToolUse", "PostToolUseFailure"]:
            p = payload(hook_event_name=ev, tool_name=tool, tool_input=dict(content_fields),
                        tool_response={"content": SECRET}, last_assistant_message=SECRET, prompt=SECRET)
            assert SECRET not in json.dumps(hook.to_record(p, now=1.0)), (tool, ev)


def test_stop_and_prompt_events_keep_no_text():
    for ev in ["Stop", "SubagentStop", "UserPromptSubmit", "SessionEnd", "SubagentStart"]:
        p = payload(hook_event_name=ev, prompt=SECRET, last_assistant_message=SECRET, agent_type="x", agent_id="a")
        assert SECRET not in json.dumps(hook.to_record(p, now=1.0))


def test_web_fetch_keeps_only_the_site():
    r = hook.to_record(payload(tool_name="WebFetch", tool_input={"url": "https://example.com/a?token=abc"}), now=1.0)
    assert r["what"] == "example.com"


def test_record_line_is_one_short_line():
    r = hook.to_record(payload(tool_name="Bash", tool_input={"command": "x" * 5000}), now=1.0)
    line = hook.to_line(r)
    assert line.endswith("\n") and line.count("\n") == 1
    assert len(line.encode()) < 4096  # one atomic append on Linux


def test_write_goes_to_the_sessions_own_file(tmp_path):
    hook.write(hook.to_record(payload(session_id="abc"), now=1.0), tmp_path)
    hook.write(hook.to_record(payload(session_id="def"), now=2.0), tmp_path)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["abc.jsonl", "def.jsonl"]


def test_session_id_cannot_escape_the_folder(tmp_path):
    hook.write(hook.to_record(payload(session_id="../../evil"), now=1.0), tmp_path)
    assert all(p.parent == tmp_path for p in tmp_path.rglob("*"))


def test_prune_removes_files_older_than_seven_days(tmp_path):
    old, new = tmp_path / "old.jsonl", tmp_path / "new.jsonl"
    old.write_text("{}\n")
    new.write_text("{}\n")
    week_ago = time.time() - 8 * 86400
    os.utime(old, (week_ago, week_ago))
    hook.prune(tmp_path)
    assert [p.name for p in tmp_path.iterdir()] == ["new.jsonl"]


def test_main_never_fails_on_bad_input(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(hook, "LOG_DIR", tmp_path)
    assert hook.main("not json") == 0
    assert hook.main("{}") == 0


def test_start_folder_path_is_kept_on_start_prompt_and_subagent_events_only(monkeypatch):
    monkeypatch.setenv("HOME", "/home/sam")
    for ev in ("SessionStart", "UserPromptSubmit", "SubagentStart"):
        assert hook.to_record(payload(hook_event_name=ev), now=1.0)["cwd"] == "~/Projects/Drawer"
    for ev in ("PreToolUse", "PostToolUse", "Stop", "SessionEnd"):
        assert "cwd" not in hook.to_record(payload(hook_event_name=ev, tool_name="Bash"), now=1.0)
