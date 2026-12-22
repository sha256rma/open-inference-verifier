"""The oiv command."""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

from oiv.config import ConfigError, default_path, load_config

HOST = "127.0.0.1"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oiv", description="Authenticate past sessions with open models against a reference.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("studio", "Open the local studio in a browser."),
                       ("replay", "Replay every past session through the rules and print the results."),
                       ("validate", "Hold the mechanisms against stored scores from an earlier scoring run."),
                       ("fetch", "Fetch references from a reference service into folders on this machine.")):
        # fetch takes no shortened flags, so that --token is never read as --token-file
        command = commands.add_parser(name, help=text, description=text, allow_abbrev=name != "fetch")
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
        if name == "fetch":
            command.add_argument("--url", default=None, help="address of the service's list of references (default from [service] in the config)")
            command.add_argument("--token-file", type=Path, default=None, help="file that holds the service's token (default from [service] in the config)")
            command.add_argument("--into", type=Path, default=None, help="folder to write the references under (default references in the cache folder)")
            command.add_argument("--only", nargs="+", default=None, metavar="ID", help="fetch only the references with these ids")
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


def _fetch(args, path: Path) -> int:
    from oiv.fetch import FetchError, entry, fetch

    config = load_config(path)
    url, token_file = args.url or config.service_url, args.token_file or config.service_token_file
    for value, what, flag, key in ((url, "The service's address", "--url", "url"),
                                   (token_file, "The file with the service's token", "--token-file", "token_file")):
        if not value:
            print(f"{what} is not set. Pass {flag}, or set {key} under [service] in {path}.", file=sys.stderr)
            return 2
    try:
        fetched = fetch(url, token_file, args.into or config.cache / "references", only=args.only)
    except FetchError as error:
        print(error, file=sys.stderr)
        return 1
    for f in fetched:
        size = f"{f.bytes / 1e6:.1f} MB" if f.bytes >= 1e6 else f"{f.bytes / 1e3:.1f} kB"
        print(f"Fetched {f.id}, {len(f.files)} files and {size}, into {f.path}")
    known = {(r.id, r.path.resolve()) for r in config.references if r.adapter == "folder" and r.path}
    new = [f for f in fetched if (f.id, f.path.resolve()) not in known]
    if not new:
        print(f"\n{path} already points there, so it needs no change.")
        return 0
    one = len(new) == 1
    print(f"\nTo use {'it' if one else 'them'}, put {'this entry' if one else 'these entries'} in {path}, in place of any entry "
          "with the same id. A session is paired with the first reference listed for its model and reasoning mode.\n")
    print("\n".join(entry(f) for f in new), end="")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = Path(args.config or default_path())
    # fetch can run before a config exists, from its flags alone. A config that was named still has to be there.
    if not path.exists() and (args.command != "fetch" or args.config):
        print(f"No config file at {path}. Copy config.example.toml there and point it at your sessions.", file=sys.stderr)
        return 2
    try:
        return {"studio": _studio, "replay": _replay, "validate": _validate, "fetch": _fetch}[args.command](args, path)
    except ConfigError as error:
        print(f"In {path}, {error}.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
