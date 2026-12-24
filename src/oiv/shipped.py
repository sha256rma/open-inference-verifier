"""Files that ship with the program and are no Python: the example config and the plugin for OpenCode.

A wheel carries them inside the package. In a checkout they stay at the top of the
repository, where somebody who reads it looks for them.
"""
from __future__ import annotations

from pathlib import Path

HERE = Path(__file__).resolve().parent


def place(name: str) -> Path:
    """Where a file or folder that ships is. Inside the package wins, and is also the answer when it is in neither place."""
    inside, top = HERE / name, HERE.parents[1] / name
    return inside if inside.exists() or not top.exists() else top
