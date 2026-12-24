"""The oiv command."""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections import Counter
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

from oiv import opencode_config, shipped
from oiv.config import ConfigError, default_path, load_config
from oiv.home import Home, HomeError, write_private
from oiv.store import CacheError

HOST = "127.0.0.1"
PROGRAMS = ("opencode",)  # what the studio can be put in front of
# What a command says when it is stopped from the keyboard before it has anything to count.
STOPPED = {"replay": "Stopped before any session was replayed.", "validate": "Stopped. No table was saved."}


def _port(text: str) -> int:
    if not (text.isascii() and text.isdigit() and 1 <= int(text) <= 65535):
        raise argparse.ArgumentTypeError("must be a whole number from 1 to 65535")
    return int(text)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="oiv", description="Find out if a host gives you the answers of the open model you pay for. Start with oiv studio.")
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("studio", "Open the local studio in a browser."),
                       ("replay", "Replay every past session through the rules and print the results."),
                       ("validate", "Hold the mechanisms against stored scores from an earlier scoring run."),
                       ("fetch", "Fetch references from a reference service into folders on this machine."),
                       ("connect", "Have OpenCode send its calls to OpenRouter through the studio, which refuses a call to a host that did not pass."),
                       ("disconnect", "Have OpenCode call OpenRouter directly again, as it did before the studio was put in between.")):
        # fetch takes no shortened flags, so that --token is never read as --token-file
        command = commands.add_parser(name, help=text, description=text, allow_abbrev=name != "fetch")
        command.add_argument("--config", type=Path, default=None, help="config file (default ~/.config/oiv/config.toml)")
        if name in ("connect", "disconnect"):
            command.add_argument("program", nargs="?", choices=PROGRAMS, default=PROGRAMS[0], help="the program, and opencode is the one there is")
        if name == "connect":
            command.add_argument("--port", type=_port, default=None, help="port the studio runs on (default from the config, 8740)")
        if name == "studio":
            command.add_argument("--port", type=_port, default=None, help="port on this machine (default from the config, 8740)")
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
            _never_repeat_a_word(command)
    return parser


def _never_repeat_a_word(command: argparse.ArgumentParser) -> None:
    """Makes the fetch command refuse a word it does not know without repeating it, since the word may be a token.

    argparse would end with "unrecognized arguments" and every such word in full.
    """
    parse = command.parse_known_args

    def parse_known_args(args=None, namespace=None):
        namespace, unknown = parse(args, namespace)
        if unknown:
            # only what reads as the name of a flag is shown, and never what follows a "="
            flags = sorted({word.split("=", 1)[0] for word in unknown if re.fullmatch(r"--[a-z][a-z-]{0,30}(=.*)?", word, re.DOTALL)})
            if any(flag.startswith("--token") for flag in flags):
                command.error("The fetch command has no --token flag, because a token typed on a command line stays in the "
                              "shell's history and can be read by other programs on this machine. Save the token in a file "
                              "and name the file with --token-file.")
            others = sum(1 for word in unknown if word.split("=", 1)[0] not in flags)
            named = flags + ([f"{others} {'other ' if flags else ''}word{'' if others == 1 else 's'}{'' if flags else ' it was given'}"]
                             if others else [])
            command.error(f"The fetch command does not know {' and '.join([', '.join(named[:-1]), named[-1]] if named[:-1] else named)}. "
                          "A word it does not know is not repeated here, since it may be a token.")
        return namespace, unknown

    command.parse_known_args = parse_known_args


def _replay(args, path: Path) -> int:
    from oiv.pipeline import Workspace

    started = time.perf_counter()
    workspace = Workspace.open(path)
    opened = time.perf_counter() - started
    pending = workspace.pending
    todo = len(pending)

    def kept() -> int:
        return sum(1 for session_id in pending if workspace.outcomes[session_id].replayed)

    try:
        seconds = workspace.run(workers=args.workers) if todo else 0.0
    except KeyboardInterrupt:
        print(f"Stopped. {kept()} of {todo} sessions replayed and kept.", file=sys.stderr)
        return 130
    except BrokenProcessPool:  # a worker was ended from outside, as a system does to a process when memory runs out
        print(f"A worker process stopped before its work was done. {kept()} of {todo} sessions were replayed and kept. "
              "Run the command again to carry on from there, with a smaller --workers if memory was short.", file=sys.stderr)
        return 1
    verdicts = Counter(o.verdict.text for o in workspace.outcomes.values())
    if args.json:
        print(json.dumps({
            "replayed": todo, "seconds": seconds, "opened_seconds": opened,
            "sessions": [{
                "id": s.id, "title": workspace.titles[s.id][0], "detail": workspace.titles[s.id][1], "model": s.claimed_model,
                "answers": s.ok, "verdict": workspace.outcomes[s.id].verdict.text, "decibans": workspace.outcomes[s.id].db,
                "error": s.error,
            } for s in workspace.sessions],
        }, indent=1))
        return 0
    print(f"{len(workspace.sessions)} sessions, {len(workspace.references)} references, rules {workspace.rules.digest}")
    print(f"Read sessions in {opened:.1f} s. Replayed {todo} sessions in {seconds:.1f} s.")
    for text, count in verdicts.most_common():
        print(f"{text}  {count}")
    for session in workspace.sessions:
        if session.error:
            print(f"Not read: {session.error}", file=sys.stderr)
    return 0


def _save_privately(path: Path, text: str) -> None:
    """Writes a file that its owner alone can read, in a folder that is private when it is made
    here. The table names sessions and gives their results, like the cache beside it."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)  # line ends are written once, by the text layer
    with open(os.open(path, flags, 0o600), "w", encoding="utf-8") as handle:
        try:
            os.chmod(path, 0o600)  # a file from before this was private is empty by now, and is closed to others before it is filled
        except OSError:
            pass
        handle.write(text)


def _validate(args, path: Path) -> int:
    from oiv.validate import render, validate

    config = load_config(path)
    report = validate(config)
    print(render(report, every_row=args.all), end="")
    if report.sections:
        _save_privately(config.cache / "validation.txt", render(report, every_row=True))
        print(f"Full table saved to {config.cache / 'validation.txt'}")
    return 0 if report.agrees else 1


def _refused(port: int) -> str:
    """Why this machine does not give the studio a port, or nothing when it does."""
    import asyncio

    async def ask() -> None:  # as the server itself asks a moment later. Nothing listens yet
        (await asyncio.get_running_loop().create_server(asyncio.Protocol, HOST, port, start_serving=False)).close()

    try:
        asyncio.run(ask())
    except OSError as error:
        return os.strerror(error.errno).lower() if error.errno else str(error)
    return ""


def _studio(args, path: Path) -> int:
    import uvicorn

    from oiv.studio.app import create_app

    config = load_config(path)
    port = args.port or config.port
    taken = _refused(port)
    if taken:  # said before anything opens, since a browser would show whatever answers on that port
        print(f"Port {port} cannot be used ({taken}). Stop a studio that still runs there, or name another port with --port.", file=sys.stderr)
        return 1
    opencode_config.refresh(f"http://{HOST}:{port}/v1", Home(config.data))
    app = create_app(path)
    if not args.no_browser:
        import threading
        import webbrowser
        threading.Timer(1.0, lambda: webbrowser.open(f"http://{HOST}:{port}/")).start()
    print(f"The studio is at http://{HOST}:{port}. Stop it with Ctrl-C.", flush=True)
    try:
        uvicorn.run(app, host=HOST, port=port, log_level="warning", timeout_graceful_shutdown=2)  # a call that goes on would keep it waiting
    finally:  # the server hands a stop from the keyboard back once it has closed, so every ending comes through here
        left = opencode_config.at_the_end(f"http://{HOST}:{port}/v1")
        if left:
            print(left, flush=True)
    return 0


def _connect(args, path: Path) -> int:
    config = load_config(path)
    port = args.port or config.port
    try:
        opencode_config.connect(f"http://{HOST}:{port}/v1", Home(config.data))
    except OSError as error:
        print(f"OpenCode's plugin folder could not be written ({error.strerror or error}).", file=sys.stderr)
        return 1
    print(f"OpenCode is connected. Its calls to OpenRouter go through the studio at http://{HOST}:{port} from now on.")
    if not _refused(port):
        print("Nothing runs at that address yet. Start the studio with  oiv studio  or name the port it runs on with --port")
    return 0


def _disconnect(args, path: Path) -> int:
    config = load_config(path)
    try:
        connected = opencode_config.put_back(Home(config.data), f"http://{HOST}:{config.port}/v1")
    except OSError as error:
        print(f"OpenCode's config could not be written ({error.strerror or error}).", file=sys.stderr)
        return 1
    print("OpenCode calls OpenRouter directly again." if connected else "OpenCode was not connected to the studio, so nothing was changed.")
    return 0


def _as_the_screen_takes_it(text: str) -> str:
    """Text for stdout, with each character that its encoding cannot take written as \\uXXXX.

    TOML reads that form inside quotes, where every such character of a printed entry is. So an
    entry printed this way is still pasted to the same values.
    """
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    try:
        text.encode(encoding)
        return text
    except LookupError:
        encoding = "ascii"
    except UnicodeEncodeError:
        pass

    def taken(character: str) -> bool:
        try:
            character.encode(encoding)
        except UnicodeEncodeError:
            return False
        return True

    return "".join(c if taken(c) else f"\\u{ord(c):04x}" if ord(c) < 0x10000 else f"\\U{ord(c):08x}" for c in text)


def _fetch(args, path: Path) -> int:
    import shlex

    from oiv.fetch import FetchError, differences, entry, fetch, open_to_others

    def say(text: str, end: str = "\n") -> None:
        print(_as_the_screen_takes_it(text), end=end)

    config = load_config(path)
    url, token_file = args.url or config.service_url, args.token_file or config.service_token_file
    for value, what, flag, key in ((url, "The service's address", "--url", "url"),
                                   (token_file, "The file with the service's token", "--token-file", "token_file")):
        if not value:
            print(f"{what} is not set. Pass {flag}, or set {key} under [service] in {path}.", file=sys.stderr)
            return 2
    if open_to_others(token_file):
        print(f"The token file {token_file} can be read by other accounts on this machine. Run "
              f"chmod 600 {shlex.quote(str(Path(token_file).expanduser()))} to keep it to this account.", file=sys.stderr)
    try:
        fetched = fetch(url, token_file, args.into or config.cache / "references", only=args.only)
    except FetchError as error:
        print(error, file=sys.stderr)
        return 1
    for f in fetched:
        size = f"{f.bytes / 1e6:.1f} MB" if f.bytes >= 1e6 else f"{f.bytes / 1e3:.1f} kB"
        say(f"Fetched {f.id}, {len(f.files)} files and {size}, into {f.path}")
    for f in fetched:
        if f.reasoning_before is not None and f.reasoning_before != f.reasoning:
            before, now = ("reasoning on" if on else "reasoning off" for on in (f.reasoning_before, f.reasoning))
            say(f"{f.id} was collected with {before} in the copy this fetch replaced and with {now} in the new one. Sessions are "
                "paired by model and reasoning mode, so it is paired with other sessions from now on.")
    # The config needs no change only where its entry for the folder states nothing the folder now gives otherwise.
    entries = {(r.id, r.path.resolve()): r for r in reversed(config.references) if r.adapter == "folder" and r.path}
    new, replace, keep, agree = [], [], [], []
    for f in fetched:
        ours = entries.get((f.id, f.path.resolve()))
        decided, kept = differences(f, ours) if ours else ([], [])
        (new if ours is None else replace if decided else keep if kept else agree).append((f, ours, decided or kept))
    if not (new or replace or keep):
        say(f"\n{path} already points there, so it needs no change.")
        return 0
    shown = lambda value: "none" if value is None else json.dumps(value, ensure_ascii=False)
    if new:
        one = len(new) == 1
        say(f"\nTo use {'it' if one else 'them'}, put {'this entry' if one else 'these entries'} in {path}, in place of any entry "
            "with the same id. A session is paired with the first reference listed for its model and reasoning mode.\n")
        say("\n".join(entry(f) for f, _, _ in new), end="")
    for f, ours, settings in replace:
        gives = " and ".join(f"gives {s} as {shown(getattr(ours, s))} where the folder now gives {shown(getattr(f, s))}" for s in settings)
        say(f"\nThe entry for {f.id} in {path} {gives}. The folder says what its answers are and the next replay would refuse "
            f"the config, so put this entry in place of it.\n\n{entry(f)}", end="")
    for f, ours, settings in keep:
        say(f"\nThe folder for {f.id} now gives another {' and another '.join(settings)} than its entry in {path}. The config "
            f"keeps its own, and this is the entry as the folder has it.\n\n{entry(f)}", end="")
    if agree:
        one = len(agree) == 1
        say(f"\nThe {'entry' if one else 'entries'} for {', '.join(f.id for f, _, _ in agree)} in {path} "
            f"{'needs' if one else 'need'} no change.")
    return 0


def _first_config(path: Path) -> None:
    """Writes the example config where there is none, so that a first start needs no file copied by hand."""
    write_private(path, shipped.place("config.example.toml").read_text(encoding="utf-8"))
    print(f"There was no config yet, so the example was written to {path}. It lists the sessions OpenCode saves on this machine.", flush=True)


def _without_config(args, path: Path) -> str:
    """Why a command cannot run while there is no config, or nothing when it can. The studio writes one at its first start,
    and fetch, connect and disconnect run from what the program takes when nothing is set."""
    if args.config:  # a config that was named has to be there, and is never made up
        return f"No config file at {path}. Copy config.example.toml there and point it at your sessions."
    if args.command in ("replay", "validate"):
        return f"No config file at {path}. Start  oiv studio  once and it writes one there."
    if args.command == "studio":
        try:
            _first_config(path)
        except OSError as error:
            return f"No config file at {path}, and none could be written there ({error.strerror or error})."
    return ""


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    path = Path(args.config or default_path())
    missing = "" if path.exists() else _without_config(args, path)
    if missing:
        print(missing, file=sys.stderr)
        return 2
    try:
        return {"studio": _studio, "replay": _replay, "validate": _validate, "fetch": _fetch, "connect": _connect,
                "disconnect": _disconnect}[args.command](args, path)
    except ConfigError as error:
        print(f"In {path}, {error}.", file=sys.stderr)
        return 2
    except HomeError as error:
        print(f"{str(error)[:1].upper()}{str(error)[1:]}.", file=sys.stderr)
        return 1
    except CacheError as error:  # held by another copy, or not usable: the store says which, in one line that names the file
        print(error, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print(STOPPED.get(args.command, "Stopped."), file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
