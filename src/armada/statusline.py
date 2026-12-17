"""Claude Code status line: plan usage for the session (5-hour) and week (7-day).

Run by Claude Code with its state as JSON on stdin; `rate_limits` holds `five_hour` and `seven_day`, each with
`used_percentage` and `resets_at` (Unix seconds). It's there only on Pro, Max and Ultra plans, after the
session's first reply, so the line stays blank until then. Standard library only, like the hook, so it starts
fast and needs no environment.

It also saves the latest figures to ~/.cache/armada/usage.json, for the board and the panel (armada.usage).
"""
import json
import os
import sys
import time
from pathlib import Path

SAVE_TO = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "armada" / "usage.json"

YELLOW_AT = 70
RED_AT = 90


def colour(pct: float) -> str:
    if pct >= RED_AT:
        return "\033[31m"
    if pct >= YELLOW_AT:
        return "\033[33m"
    return "\033[32m"


def when(resets_at: float, now: float) -> str:
    t = time.localtime(resets_at)
    if resets_at - now < 24 * 3600:
        return time.strftime("%H:%M", t)
    return time.strftime("%a %H:%M", t)


def part(label: str, window: dict | None, now: float) -> str | None:
    if not isinstance(window, dict) or window.get("used_percentage") is None:
        return None
    pct = float(window["used_percentage"])
    text = f"{label} {colour(pct)}{pct:.0f}%\033[0m"
    if window.get("resets_at"):
        text += f" \033[2m· resets {when(float(window['resets_at']), now)}\033[0m"
    return text


def render(data: dict, now: float | None = None) -> str:
    now = time.time() if now is None else now
    limits = data.get("rate_limits") or {}
    parts = [
        p
        for p in (
            part("Session", limits.get("five_hour"), now),
            part("Week", limits.get("seven_day"), now),
        )
        if p
    ]
    return " │ ".join(parts)


def save(limits: dict, now: float, to: Path | None = None) -> None:
    """Write the figures for Armada, all at once (a reader never sees half a file). Never fails the line."""
    to = to or SAVE_TO
    try:
        to.parent.mkdir(parents=True, exist_ok=True)
        tmp = to.with_name(f".usage.{os.getpid()}.tmp")
        tmp.write_text(json.dumps({"saved_at": now, **{k: limits[k] for k in ("five_hour", "seven_day") if k in limits}}))
        os.replace(tmp, to)
    except OSError:
        pass


def main(stdin=None, to: Path | None = None) -> None:
    try:
        data = json.load(stdin or sys.stdin)
    except (json.JSONDecodeError, ValueError):
        data = {}
    data = data if isinstance(data, dict) else {}
    print(render(data))
    limits = data.get("rate_limits")
    if isinstance(limits, dict) and limits:
        save(limits, time.time(), to)


if __name__ == "__main__":
    main()
