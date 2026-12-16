"""armada: the board.  armada log: the stream.  armada sessions: what's running.  armada alerts: phone alerts."""
import argparse
import json
import re
import shutil
import sys
import time

from armada.hook import LOG_DIR
from armada.store import HISTORY_HOURS, Board, Tail, ago, label_sessions, log_line, shown_status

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


def list_sessions(since: float, as_json: bool = False) -> None:
    from armada.transcripts import Transcripts, mark_finished

    board, transcripts = Board(), Transcripts()
    for r in Tail(LOG_DIR, since=time.time() - since).read():
        board.apply(r)
    mark_finished(board, transcripts)
    labels, now = label_sessions(board.sessions()), time.time()
    rows = board.rows(hide_finished=True, now=now)
    if as_json:
        print(json.dumps(rows_json(rows, labels, transcripts, now), ensure_ascii=False))
        return
    live = {}
    for row in rows:
        live.setdefault(row.sid, []).append(row)
    if not live:
        print("No sessions running.")
    for sid, rows in live.items():
        agents = ", ".join(r.agent for r in rows if r.aid)
        print(f"{labels[sid]:<20} {shown_status(rows[0], now):<8} {sid}" + (f"   agents: {agents}" if agents else ""))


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


def watch_alerts(wait: float, dry_run: bool) -> None:
    from armada.alerts import HEARTBEAT, NOTIFY, Alerts, Rules, send, take_lock

    if not dry_run and not shutil.which(NOTIFY):
        sys.exit(f"armada alerts: can't find the {NOTIFY} command (set ARMADA_NOTIFY, or use --dry-run)")
    from armada.transcripts import Transcripts, mark_finished

    board, alerts, transcripts = Board(), Alerts(Rules(wait_after=wait)), Transcripts()
    tail = Tail(LOG_DIR, since=time.time() - HISTORY_HOURS * 3600)
    print(f"Watching for alerts (waiting over {ago(wait)}, stalls, failure bursts). Ctrl+C to stop.", flush=True)
    beat, lock, told = 0.0, None, False
    try:
        while True:
            for r in tail.read():
                board.apply(r)
            mark_finished(board, transcripts)
            now, labels = time.time(), label_sessions(board.sessions())
            first = not alerts.primed
            if not dry_run and not lock:
                lock = take_lock(LOG_DIR)
                if lock and told:
                    print(f"{time.strftime('%H:%M:%S')}  the other armada stopped: sending alerts from here now", flush=True)
                elif not lock and not told:
                    print("Another armada (a board or armada alerts) is sending alerts; this one takes over if it stops.",
                          flush=True)
                    told = True
            for title, message in alerts.due(board, labels, now):
                if dry_run:
                    sent = "would send"
                elif not lock:
                    sent = "left to the other armada"
                else:
                    sent = "sent" if send(title, message) else "FAILED to send"
                print(f"{time.strftime('%H:%M:%S')}  {sent}: {title}: {message}", flush=True)
            if first:
                lines = alerts.watching(board, labels, now)
                print("Sessions now:" if lines else "No sessions running yet.", *lines, sep="\n  ", flush=True)
            if now - beat >= HEARTBEAT:
                if not first:
                    count = len(alerts.watching(board, labels, now))
                    print(f"{time.strftime('%H:%M:%S')}  still watching {count} session{'s' * (count != 1)}", flush=True)
                beat = now
            time.sleep(5)
    except KeyboardInterrupt:
        pass


def parse(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(
        prog="armada",
        description="Live view of Claude Code agents and subagents.",
        epilog="armada [PROJECT] opens the board; armada log [PROJECT] [--since 1h] streams; armada sessions lists; "
               "armada alerts sends phone alerts; armada install / uninstall adds or removes the hook.",
    )
    sub = ap.add_subparsers(dest="cmd")
    bp = sub.add_parser("board", help="the full-screen board (the default)")
    bp.add_argument("project", nargs="?", help="only this project (the folder a session started in)")
    bp.add_argument("--no-alerts", dest="alerts", action="store_false", help="don't send phone alerts from the board")
    lp = sub.add_parser("log", help="stream every event as it happens")
    lp.add_argument("project", nargs="?", help="only this project (the folder a session started in)")
    lp.add_argument("--since", type=parse_since, default=parse_since("10m"), help="look back first, e.g. 1h (default 10m)")
    sp = sub.add_parser("sessions", help="list running sessions")
    sp.add_argument("--since", type=parse_since, default=HISTORY_HOURS * 3600)
    sp.add_argument("--json", action="store_true", help="one JSON list of running agents (for the panel)")
    ap_ = sub.add_parser("alerts", help="send phone alerts (with notify) while this runs")
    ap_.add_argument("--wait", type=parse_since, default=parse_since("5m"),
                     help="alert when Claude has waited for you this long (default 5m)")
    ap_.add_argument("--dry-run", action="store_true", help="print alerts instead of sending them")
    sub.add_parser("install", help="add Armada's hook to Claude Code's settings.json (shows the change, asks first)")
    sub.add_parser("uninstall", help="remove Armada's hook from Claude Code's settings.json (shows the change, asks first)")
    if not argv or argv[0] not in ("board", "log", "sessions", "alerts", "install", "uninstall", "-h", "--help"):
        argv = ["board", *argv]  # `armada` and `armada PROJECT` open the board
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse(sys.argv[1:] if argv is None else argv)

    if args.cmd == "log":
        stream(args.project, args.since)
    elif args.cmd == "sessions":
        list_sessions(args.since, args.json)
    elif args.cmd == "alerts":
        watch_alerts(args.wait, args.dry_run)
    elif args.cmd in ("install", "uninstall"):
        from armada import install

        install.install() if args.cmd == "install" else install.uninstall()
    else:
        from armada.board import ArmadaApp

        ArmadaApp(project=args.project, alerts=args.alerts).run()


if __name__ == "__main__":
    main(sys.argv[1:])
