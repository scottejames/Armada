"""`armada install` / `armada uninstall`: add or remove Armada's hook in Claude Code's settings.json.

Shows the exact change and asks before writing; keeps a backup of the old file. Touches only Armada's own
entries (a command ending in armada/hook.py), never other settings or other hooks.
"""
import copy
import difflib
import json
import os
import shutil
import tempfile
from pathlib import Path

from armada import hook
from armada.transcripts import CLAUDE_DIR

EVENTS = ["SessionStart", "SessionEnd", "UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure",
          "Stop", "SubagentStart", "SubagentStop"]
MARK = "armada/hook.py"  # how Armada's own entries are recognised


def hook_command() -> str:
    """Standard-library Python running the hook file this armada was installed from."""
    python = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else (shutil.which("python3") or "python3")
    return f"{python} {Path(hook.__file__).resolve()}"


def _ours(h) -> bool:
    return isinstance(h, dict) and str(h.get("command", "")).endswith(MARK)


def without_hooks(settings: dict) -> dict:
    """The settings with every Armada hook entry removed, and any group or event left empty by that."""
    out = copy.deepcopy(settings)
    hooks = out.get("hooks")
    if not isinstance(hooks, dict):
        return out
    for event in list(hooks):
        groups = hooks[event] if isinstance(hooks[event], list) else []
        kept = []
        for group in groups:
            if isinstance(group, dict) and isinstance(group.get("hooks"), list):
                inner = [h for h in group["hooks"] if not _ours(h)]
                if inner:
                    kept.append(group | {"hooks": inner})
                elif not group["hooks"]:
                    kept.append(group)  # someone else's empty group: not ours to tidy
            else:
                kept.append(group)
        if kept:
            hooks[event] = kept
        elif isinstance(hooks[event], list):
            del hooks[event]
    if not hooks:
        del out["hooks"]
    return out


def with_hooks(settings: dict, command: str) -> dict:
    """The settings with Armada's hook on every event, once, pointing at `command`. Unchanged if already so."""
    hooks = settings.get("hooks") if isinstance(settings.get("hooks"), dict) else {}
    found = {e: [h for g in hooks.get(e, []) if isinstance(g, dict) and isinstance(g.get("hooks"), list)
                 for h in g["hooks"] if _ours(h)] for e in EVENTS}
    if all(len(hs) == 1 and hs[0].get("command") == command for hs in found.values()):
        return copy.deepcopy(settings)
    out = without_hooks(settings)
    hooks = out.setdefault("hooks", {})
    for event in EVENTS:
        hooks.setdefault(event, []).append({"hooks": [{"type": "command", "command": command, "async": True}]})
    return out


def _text(settings: dict) -> list[str]:
    return (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").splitlines(keepends=True) if settings else []


def change(path: Path, update, ask=input, say=print) -> bool:
    """Show the change `update` makes to the settings file and write it if the answer is yes. True if written."""
    old = json.loads(path.read_text()) if path.exists() else {}
    if not isinstance(old, dict):
        say(f"{path} isn't a JSON object; leaving it alone.")
        return False
    new = update(old)
    if new == old:
        say(f"Nothing to change in {path}.")
        return False
    say("".join(difflib.unified_diff(_text(old), _text(new), str(path), f"{path} (new)")))
    try:
        answer = ask(f"Write this to {path}? [y/N] ")
    except EOFError:
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        say("Not changed.")
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        backup = path.with_name(path.name + ".armada-backup")
        shutil.copy2(path, backup)
        say(f"Old file kept as {backup}.")
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".settings-")
    with os.fdopen(fd, "w") as f:
        json.dump(new, f, indent=2, ensure_ascii=False)
        f.write("\n")
    if path.exists():
        shutil.copymode(path, tmp)
    os.replace(tmp, path)  # all or nothing: Claude Code never reads a half-written file
    say("Written. Sessions already open pick it up when restarted.")
    return True


def settings_path() -> Path:
    return CLAUDE_DIR / "settings.json"


def install() -> bool:
    return change(settings_path(), lambda s: with_hooks(s, hook_command()))


def uninstall() -> bool:
    return change(settings_path(), without_hooks)
