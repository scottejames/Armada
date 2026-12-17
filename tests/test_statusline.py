import io
import json
import time

from armada import statusline, usage
from armada.statusline import render

NOW = 1_800_000_000.0
RESET, GREEN, YELLOW, RED = "\033[0m", "\033[32m", "\033[33m", "\033[31m"


def limits(session=None, week=None):
    out = {}
    if session is not None:
        out["five_hour"] = {"used_percentage": session, "resets_at": NOW + 3600}
    if week is not None:
        out["seven_day"] = {"used_percentage": week, "resets_at": NOW + 3 * 86400}
    return {"rate_limits": out}


def plain(text: str) -> str:
    for code in (RESET, GREEN, YELLOW, RED, "\033[2m"):
        text = text.replace(code, "")
    return text


def test_session_and_week_with_reset_times():
    hour = time.strftime("%H:%M", time.localtime(NOW + 3600))
    week = time.strftime("%a %H:%M", time.localtime(NOW + 3 * 86400))
    assert plain(render(limits(23.5, 41.2), NOW)) == f"Session 24% · resets {hour} │ Week 41% · resets {week}"


def test_colours_turn_yellow_at_70_and_red_at_90():
    assert f"{GREEN}69%" in render(limits(69), NOW)
    assert f"{YELLOW}70%" in render(limits(70), NOW)
    assert f"{RED}90%" in render(limits(90), NOW)


def test_blank_without_figures_and_one_window_alone():
    assert render({}, NOW) == ""
    assert render({"rate_limits": None}, NOW) == ""
    assert plain(render(limits(week=41), NOW)).startswith("Week 41%")


def test_main_prints_the_line_and_saves_figures_for_armada(tmp_path, capsys):
    to = tmp_path / "armada" / "usage.json"
    statusline.main(io.StringIO(json.dumps(limits(23.5, 41.2))), to)
    assert plain(capsys.readouterr().out).startswith("Session 24%")
    saved = json.loads(to.read_text())
    assert saved["five_hour"]["used_percentage"] == 23.5 and saved["seven_day"]["used_percentage"] == 41.2
    assert usage.current(saved["saved_at"], to) == "Session 24% · Week 41%"  # what the board then shows
    assert list(to.parent.iterdir()) == [to]  # no temporary file left behind


def test_bad_input_prints_a_blank_line_and_saves_nothing(tmp_path, capsys):
    to = tmp_path / "usage.json"
    for text in ("not json", "[]", "{}"):
        statusline.main(io.StringIO(text), to)
    assert capsys.readouterr().out == "\n\n\n"
    assert not to.exists()


def test_writes_where_armada_reads():
    assert statusline.SAVE_TO == usage.USAGE_FILE
