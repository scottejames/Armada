"""Plan usage, session (5-hour) and week (7-day), as Claude Code last reported it.

Claude Code gives these figures only to a status line command, not to hooks or transcripts. A status line
script saves them to `~/.cache/armada/usage.json` (see the README); this reads that file. Percentages only.
"""
import json
import time
from pathlib import Path

from armada.hook import LOG_DIR

USAGE_FILE = LOG_DIR / "usage.json"
STALE_AFTER = 5 * 60  # older than this, say when the figures are from
WINDOWS = (("five_hour", "Session"), ("seven_day", "Week"))


def read_usage(path: Path = USAGE_FILE) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def usage_text(data: dict, now: float) -> str:
    """`Session 23% · Week 41%`, plus `(as of 14:05)` when old; a window past its reset time is left out."""
    parts = []
    for key, label in WINDOWS:
        w = data.get(key)
        if not isinstance(w, dict) or not isinstance(w.get("used_percentage"), (int, float)):
            continue
        resets = w.get("resets_at")
        if isinstance(resets, (int, float)) and resets <= now:
            continue  # it has reset since: the saved figure is no longer true
        parts.append(f"{label} {w['used_percentage']:.0f}%")
    if not parts:
        return ""
    text = " · ".join(parts)
    saved = data.get("saved_at")
    if isinstance(saved, (int, float)) and now - saved > STALE_AFTER:
        text += f" (as of {time.strftime('%H:%M', time.localtime(saved))})"
    return text


def current(now: float | None = None, path: Path | None = None) -> str:
    return usage_text(read_usage(path or USAGE_FILE), time.time() if now is None else now)
