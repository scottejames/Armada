import json

from armada.install import EVENTS, change, with_hooks, without_hooks
from armada.cli import parse

CMD = "/usr/bin/python3 /home/sam/Projects/Armada/src/armada/hook.py"
OTHER = {"type": "command", "command": "~/.local/bin/my-own-hook"}


def theirs():
    """Someone's settings: other options, another hook on one event, an empty group."""
    return {"model": "opus", "hooks": {"PreToolUse": [{"matcher": "Bash", "hooks": [OTHER]}],
                                       "Notification": [{"hooks": []}]}}


def ours(settings):
    return [h for gs in settings.get("hooks", {}).values() for g in gs for h in g.get("hooks", [])
            if h.get("command", "").endswith("armada/hook.py")]


def test_install_adds_one_entry_per_event_and_keeps_everything_else():
    new = with_hooks(theirs(), CMD)
    assert len(ours(new)) == len(EVENTS) == 9
    assert new["model"] == "opus" and new["hooks"]["PreToolUse"][0] == {"matcher": "Bash", "hooks": [OTHER]}
    assert new["hooks"]["Notification"] == [{"hooks": []}]
    assert all(h == {"type": "command", "command": CMD, "async": True} for h in ours(new))


def test_install_twice_changes_nothing_and_a_moved_hook_is_updated():
    once = with_hooks(theirs(), CMD)
    assert with_hooks(once, CMD) == once
    moved = with_hooks(once, "/usr/bin/python3 /opt/armada/hook.py")
    assert {h["command"] for h in ours(moved)} == {"/usr/bin/python3 /opt/armada/hook.py"}


def test_uninstall_removes_only_ours_and_tidies_what_it_emptied():
    assert without_hooks(with_hooks(theirs(), CMD)) == theirs()
    assert without_hooks(with_hooks({}, CMD)) == {}
    shared = {"hooks": {"Stop": [{"hooks": [OTHER, {"type": "command", "command": CMD}]}]}}
    assert without_hooks(shared) == {"hooks": {"Stop": [{"hooks": [OTHER]}]}}


def test_change_asks_first_and_writes_only_on_yes_with_a_backup(tmp_path):
    path, said = tmp_path / "settings.json", []
    path.write_text(json.dumps(theirs()))
    before = path.read_text()
    assert not change(path, lambda s: with_hooks(s, CMD), ask=lambda q: "n", say=said.append)
    assert path.read_text() == before and "Not changed." in said
    assert any("+" in line and "armada/hook.py" in line for line in "".join(said).splitlines())  # showed the change
    assert not change(path, lambda s: with_hooks(s, CMD), ask=lambda q: (_ for _ in ()).throw(EOFError()), say=said.append)
    assert path.read_text() == before  # no terminal to answer: nothing written
    assert change(path, lambda s: with_hooks(s, CMD), ask=lambda q: "y", say=said.append)
    assert len(ours(json.loads(path.read_text()))) == 9
    assert (tmp_path / "settings.json.armada-backup").read_text() == before
    said.clear()
    assert not change(path, lambda s: with_hooks(s, CMD), ask=lambda q: "y", say=said.append)
    assert said == [f"Nothing to change in {path}."]


def test_change_creates_a_missing_file_and_leaves_a_strange_one_alone(tmp_path):
    path = tmp_path / "new" / "settings.json"
    assert change(path, lambda s: with_hooks(s, CMD), ask=lambda q: "yes", say=lambda m: None)
    assert len(ours(json.loads(path.read_text()))) == 9
    odd = tmp_path / "odd.json"
    odd.write_text("[1, 2]")
    assert not change(odd, without_hooks, ask=lambda q: "y", say=lambda m: None) and odd.read_text() == "[1, 2]"


def test_install_commands_parse():
    assert parse(["install"]).cmd == "install" and parse(["uninstall"]).cmd == "uninstall"
