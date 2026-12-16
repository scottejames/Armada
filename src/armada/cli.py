"""armada: the board.  armada log: the stream.  armada sessions: what's running."""
import argparse
import re
import sys
import time

from armada.hook import LOG_DIR
from armada.store import Board, Tail, label_sessions, log_line

COLOURS = ["cyan", "magenta", "green", "yellow", "blue", "bright_red", "bright_cyan", "bright_magenta"]


def parse_since(text: str) -> float:
    """'30m', '2h', '1d' or '45s' as seconds."""
    m = re.fullmatch(r"(\d+)([smhd])", text.strip())
    if not m:
        raise argparse.ArgumentTypeError("use a number and s, m, h or d, like 30m or 2h")
    return int(m[1]) * {"s": 1, "m": 60, "h": 3600, "d": 86400}[m[2]]


def stream(project: str | None, since: float) -> None:
    from rich.console import Console

    console, tail, sessions, colour = Console(highlight=False), Tail(LOG_DIR, since=time.time() - since), {}, {}
    try:
        while True:
            for r in tail.read():
                sessions[r["sid"]] = r.get("proj", "")
                if project and r.get("proj") != project:
                    continue
                colour.setdefault(r["sid"], COLOURS[len(colour) % len(COLOURS)])
                label = label_sessions(sessions)[r["sid"]]
                style = "bold red" if r.get("fail") else colour[r["sid"]]
                console.print(log_line(r, label), style=style, markup=False, no_wrap=True, overflow="ellipsis")
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass


def list_sessions(since: float) -> None:
    board = Board()
    for r in Tail(LOG_DIR, since=time.time() - since).read():
        board.apply(r)
    labels = label_sessions(board.sessions())
    live = {}
    for row in board.rows(hide_finished=True):
        live.setdefault(row.sid, []).append(row)
    if not live:
        print("No sessions running.")
    for sid, rows in live.items():
        agents = ", ".join(r.agent for r in rows if r.aid)
        print(f"{labels[sid]:<20} {rows[0].status:<8} {sid}" + (f"   agents: {agents}" if agents else ""))


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="armada",
        description="Live view of Claude Code agents and subagents.",
        epilog="armada [PROJECT] opens the board; armada log [PROJECT] [--since 1h] streams; armada sessions lists.",
    )
    sub = ap.add_subparsers(dest="cmd")
    bp = sub.add_parser("board", help="the full-screen board (the default)")
    bp.add_argument("project", nargs="?", help="only this project (the folder a session started in)")
    lp = sub.add_parser("log", help="stream every event as it happens")
    lp.add_argument("project", nargs="?", help="only this project (the folder a session started in)")
    lp.add_argument("--since", type=parse_since, default=parse_since("10m"), help="look back first, e.g. 1h (default 10m)")
    sp = sub.add_parser("sessions", help="list running sessions")
    sp.add_argument("--since", type=parse_since, default=parse_since("12h"))
    if not argv or argv[0] not in ("board", "log", "sessions", "-h", "--help"):
        argv = ["board", *argv]  # `armada` and `armada PROJECT` open the board
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse(sys.argv[1:] if argv is None else argv)

    if args.cmd == "log":
        stream(args.project, args.since)
    elif args.cmd == "sessions":
        list_sessions(args.since)
    else:
        from armada.board import ArmadaApp

        ArmadaApp(project=args.project).run()


if __name__ == "__main__":
    main(sys.argv[1:])
