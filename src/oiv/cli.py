"""The oiv command."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from oiv.config import default_path, load_config

HOST = "127.0.0.1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oiv", description="Authenticate past sessions with open models against a reference.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("studio", "Open the local studio in a browser."),
                       ("replay", "Replay every past session through the rules and print the results."),
                       ("validate", "Hold the mechanisms against stored scores from an earlier scoring run.")):
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("--config", type=Path, default=None, help="config file (default ~/.config/oiv/config.toml)")
        if name == "studio":
            command.add_argument("--port", type=int, default=None, help="port on this machine (default from the config, 8740)")
            command.add_argument("--presenting", action="store_true", help="start with host names hidden")
            command.add_argument("--no-browser", action="store_true", help="do not open a browser window")
        if name == "replay":
            command.add_argument("--workers", type=int, default=None, help="worker processes (0 replays in this process)")
            command.add_argument("--json", action="store_true", help="print results as JSON")
        if name == "validate":
            command.add_argument("--all", action="store_true", help="list every session, not only those that differ")
    return parser


def _replay(args, path: Path) -> int:
    from oiv.pipeline import Workspace

    started = time.perf_counter()
    workspace = Workspace.open(path)
    opened = time.perf_counter() - started
    todo = len(workspace.pending)
    seconds = workspace.run(workers=args.workers) if todo else 0.0
    verdicts = Counter(o.verdict.text for o in workspace.outcomes.values())
    if args.json:
        print(json.dumps({
            "replayed": todo, "seconds": seconds, "opened_seconds": opened,
            "sessions": [{
                "id": s.id, "title": workspace.titles[s.id][0], "detail": workspace.titles[s.id][1], "model": s.claimed_model,
                "answers": s.ok, "verdict": workspace.outcomes[s.id].verdict.text, "decibans": workspace.outcomes[s.id].db,
            } for s in workspace.sessions],
        }, indent=1))
        return 0
    print(f"{len(workspace.sessions)} sessions, {len(workspace.references)} references, rules {workspace.rules.digest}")
    print(f"Read sessions in {opened:.1f} s. Replayed {todo} sessions in {seconds:.1f} s.")
    for text, count in verdicts.most_common():
        print(f"{text}  {count}")
    return 0


def _validate(args, path: Path) -> int:
    from oiv.validate import render, validate

    config = load_config(path)
    report = validate(config)
    print(render(report, every_row=args.all), end="")
    if report.sections:
        config.cache.mkdir(parents=True, exist_ok=True)
        (config.cache / "validation.txt").write_text(render(report, every_row=True), encoding="utf-8")
        print(f"Full table saved to {config.cache / 'validation.txt'}")
    return 0 if report.agrees else 1


def _studio(args, path: Path) -> int:
    import uvicorn

    from oiv.studio.app import create_app

    config = load_config(path)
    port = args.port or config.port
    app = create_app(path, presenting=args.presenting or config.presenting)
    if not args.no_browser:
        import threading
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{HOST}:{port}/")).start()
    uvicorn.run(app, host=HOST, port=port, log_level="warning")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = args.config or default_path()
    if not Path(path).exists():
        print(f"No config file at {path}. Copy config.example.toml there and point it at your sessions.", file=sys.stderr)
        return 2
    return {"studio": _studio, "replay": _replay, "validate": _validate}[args.command](args, Path(path))


if __name__ == "__main__":
    raise SystemExit(main())
