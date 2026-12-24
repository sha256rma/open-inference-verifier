"""Rules every file in the repository has to keep. Used by test_repo_rules.py.

Banned words are stored reversed, so this file can sit in the repository it guards.
"""
from __future__ import annotations

import ast
import subprocess
from pathlib import Path

_REVERSED = [
    "yelhcteb", "amgine", "gnirut", "ebmob", "sumsirubnab", "sussoloc",  # the private analogy
    "is.detacitnehtua", "rtstuor", "hcnebfer", "sbal gahb", "sbalgahb",  # services and private code
    "keespeed", "ayekitrak",  # the maker and the owner, which only the data may name
]
BANNED = [w[::-1] for w in _REVERSED]
LONG_DASHES = ["\u2014", "\u2013"]
NETWORK_MODULES = {
    "socket", "ssl", "http", "urllib", "urllib3", "requests", "httpx", "httpx2", "httpcore", "httpcore2", "aiohttp",
    "websockets", "ftplib", "smtplib", "telnetlib", "xmlrpc", "grpc",
}
# The modules of this program that open a connection, and those that ask a host through them.
CONNECTING_MODULES = {"oiv.fetch", "oiv.wire", "oiv.ask", "oiv.hub", "oiv.weights"}
OFFLINE_PACKAGES = ["src/oiv/mechanisms", "src/oiv/score", "src/oiv/rules", "src/oiv/references"]
TEXT_SUFFIXES = {".py", ".md", ".toml", ".html", ".css", ".js", ".json", ".txt", ".cfg", ".yml", ".yaml", ""}


def repo_files(root: Path) -> list[Path]:
    """Every file git would track: committed, staged or new, minus ignored ones."""
    out = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
        cwd=root, capture_output=True, text=True, check=True,
    ).stdout.splitlines()
    return [root / line for line in out if (root / line).is_file()]


def text_violations(path: Path) -> list[str]:
    """Banned words and long dashes in one file's name and text."""
    found = []
    lowered_name = path.name.lower()
    found += [f"{path}: file name holds a banned word" for w in BANNED if w in lowered_name]
    if path.suffix.lower() not in TEXT_SUFFIXES:
        return found
    try:
        text = path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return found
    lowered = text.lower()
    for number, line in enumerate(lowered.splitlines(), 1):
        if any(w in line for w in BANNED):
            found.append(f"{path}:{number}: banned word")
    for number, line in enumerate(text.splitlines(), 1):
        if any(d in line for d in LONG_DASHES):
            found.append(f"{path}:{number}: long dash")
    return found


def network_imports(path: Path) -> list[str]:
    """Imports of network modules in one Python file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    found = []
    for node in ast.walk(tree):
        names = []
        if isinstance(node, ast.Import):
            names = [alias.name for alias in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module]
        for name in names:
            if name.split(".")[0] in NETWORK_MODULES:
                found.append(f"{path}:{node.lineno}: imports {name}")
    return found


def connecting_imports(path: Path) -> list[str]:
    """Imports of this program's own connecting modules in one Python file, by either way of writing them."""
    found = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
        if isinstance(node, ast.ImportFrom):
            names = [node.module, *(f"{node.module}.{alias.name}" for alias in node.names)]
        found += [f"{path}:{node.lineno}: imports {name}" for name in names if name in CONNECTING_MODULES]
    return found


def violations(root: Path) -> list[str]:
    found = []
    files = repo_files(root)
    for path in files:
        found += text_violations(path)
    for package in OFFLINE_PACKAGES:
        for path in files:
            if path.suffix == ".py" and (root / package) in path.parents:
                found += network_imports(path) + connecting_imports(path)
    return found
