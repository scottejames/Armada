import json

from armada.board import usage_cells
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


def test_usage_cells_colour_as_context_fills():
    cell = lambda ctx: usage_cells(Usage(model="claude-opus-5-5", context=ctx, outputs={"m": 52_000}))
    text, out = cell(153_000)
    assert (str(text), text.style, out) == ("153k 15%", "", "52k")
    assert cell(700_000)[0].style == "yellow"
    assert cell(900_000)[0].style == "bold red"
    assert str(usage_cells(Usage(model="other", context=5000, outputs={"m": 1}))[0]) == "5.0k"
    assert usage_cells(None) == usage_cells(Usage())
