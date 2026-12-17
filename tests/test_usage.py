import json
import time

from armada import usage
from armada.usage import read_usage, usage_text

NOW = 1_800_000_000.0


def test_session_and_week_as_whole_percentages():
    data = {"saved_at": NOW - 10, "five_hour": {"used_percentage": 23.5, "resets_at": NOW + 3600},
            "seven_day": {"used_percentage": 41.2, "resets_at": NOW + 86400}}
    assert usage_text(data, NOW) == "Session 24% · Week 41%"


def test_a_window_past_its_reset_is_left_out():
    data = {"saved_at": NOW - 10, "five_hour": {"used_percentage": 95, "resets_at": NOW - 1},
            "seven_day": {"used_percentage": 41, "resets_at": NOW + 86400}}
    assert usage_text(data, NOW) == "Week 41%"


def test_old_figures_say_when_they_are_from():
    saved = NOW - usage.STALE_AFTER - 1
    data = {"saved_at": saved, "seven_day": {"used_percentage": 41, "resets_at": NOW + 86400}}
    assert usage_text(data, NOW) == f"Week 41% (as of {time.strftime('%H:%M', time.localtime(saved))})"


def test_nothing_known_shows_nothing():
    assert usage_text({}, NOW) == ""
    assert usage_text({"five_hour": {"used_percentage": "lots"}, "seven_day": None}, NOW) == ""


def test_missing_or_broken_file_reads_as_nothing(tmp_path):
    assert read_usage(tmp_path / "none.json") == {}
    (tmp_path / "bad.json").write_text("{half")
    assert read_usage(tmp_path / "bad.json") == {}
    (tmp_path / "list.json").write_text("[]")
    assert read_usage(tmp_path / "list.json") == {}


def test_current_reads_the_file(tmp_path):
    f = tmp_path / "usage.json"
    f.write_text(json.dumps({"saved_at": NOW, "five_hour": {"used_percentage": 7, "resets_at": NOW + 60}}))
    assert usage.current(NOW, f) == "Session 7%"
