"""armada: the board.  armada sessions --json: running agents and plan usage, for the panel.  armada install / uninstall: the hook."""
import argparse
import json
import sys
import time

from armada.hook import LOG_DIR
from armada.store import HISTORY_HOURS, Board, Tail, ago, label_sessions, shown_status


def sessions_json() -> None:
    """Print the board's running agents and plan usage as one JSON object (the panel beside the chat reads this)."""
    from armada import usage
    from armada.transcripts import Transcripts, mark_finished

    board, transcripts = Board(), Transcripts()
    for r in Tail(LOG_DIR, since=time.time() - HISTORY_HOURS * 3600).read():
        board.apply(r)
    mark_finished(board, transcripts)
    labels, now = label_sessions(board.sessions()), time.time()
    agents = rows_json(board.rows(hide_finished=True, now=now), labels, transcripts, now)
    print(json.dumps({"agents": agents, "usage": usage.current(now)}, ensure_ascii=False))


def rows_json(rows, labels: dict[str, str], transcripts, now: float) -> list[dict]:
    """The board's rows as plain text, cell by cell, for the panel beside the chat."""
    from armada.board import activity, context_cell, session_cell

    return [{
        "session": str(session_cell(labels.get(r.sid, r.proj), r.work, 40)),
        "agent": r.agent,
        "subagent": bool(r.aid),
        "status": shown_status(r, now),
        "for": ago(now - r.since),
        "ctx": str(context_cell(transcripts.get(r.sid, r.aid))),
        "activity": str(activity(r)),
    } for r in rows]


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="armada",
        description="Live view of Claude Code agents and subagents.",
        epilog="armada [PROJECT] opens the board (it also sends phone alerts); "
               "armada install / uninstall adds or removes the hook.",
    )
    sub = ap.add_subparsers(dest="cmd")
    bp = sub.add_parser("board", help="the full-screen board (the default)")
    bp.add_argument("project", nargs="?", help="only this project (the folder a session started in)")
    bp.add_argument("--no-alerts", dest="alerts", action="store_false", help="don't send phone alerts from the board")
    sp = sub.add_parser("sessions", help="running agents as JSON, for the panel beside the chat")
    sp.add_argument("--json", action="store_true", required=True, help="running agents and plan usage, as one JSON object")
    sub.add_parser("install", help="add Armada's hook to Claude Code's settings.json (shows the change, asks first)")
    sub.add_parser("uninstall", help="remove Armada's hook from Claude Code's settings.json (shows the change, asks first)")
    if not argv or argv[0] not in ("board", "sessions", "install", "uninstall", "-h", "--help"):
        argv = ["board", *argv]  # `armada` and `armada PROJECT` open the board
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse(sys.argv[1:] if argv is None else argv)

    if args.cmd == "sessions":
        sessions_json()
    elif args.cmd in ("install", "uninstall"):
        from armada import install

        install.install() if args.cmd == "install" else install.uninstall()
    else:
        from armada.board import ArmadaApp

        ArmadaApp(project=args.project, alerts=args.alerts).run()


if __name__ == "__main__":
    main(sys.argv[1:])
