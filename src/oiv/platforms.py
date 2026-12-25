"""The platforms whose sessions this program reads, and which of them a source belongs to."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Platform:
    id: str  # what a config and an address call it
    name: str  # what a page calls it


PLATFORMS = (Platform("opencode", "OpenCode"), Platform("routstr", "Routstr"), Platform("openrouter", "OpenRouter"))


def platform_of(source) -> Platform | None:
    """The platform of a source in the config. The one it names comes first. Else its other settings tell, and None when they do not."""
    if source.platform:
        named = source.platform
    elif source.adapter == "opencode":
        named = "opencode"
    elif source.proxy_db:  # the Routstr daemon keeps this file
        named = "routstr"
    else:
        named = "openrouter" if source.via == "openrouter" else None
    return next((platform for platform in PLATFORMS if platform.id == named), None)
