"""What the tests of the studio's pages share: a studio over a made-up data folder, and ways to read a page."""
from __future__ import annotations

import html
import re
from http.cookiejar import DefaultCookiePolicy
from pathlib import Path

from fastapi.testclient import TestClient

from oiv.studio.app import create_app

ALL = "/?sort=updated"  # the first page with every session on it. Without a word in the address it shows coding sessions alone


def start(root: Path, admin: bool = False, **options) -> TestClient:
    """A studio over the config in a folder. It reads and works before it answers, so nothing has to be waited for.
    `admin` writes the switch for the owner's pages into the config."""
    config = root / "config.toml"
    if admin and "\nadmin = true\n" not in "\n" + (text := config.read_text(encoding="utf-8")):
        config.write_text(text.replace("[studio]\n", "[studio]\nadmin = true\n", 1) if "[studio]\n" in text else f"[studio]\nadmin = true\n{text}",
                          encoding="utf-8")
    client = TestClient(create_app(root / "config.toml", allowed_hosts=["testserver"], **{"background": False, **options}))
    client.cookies.jar.set_policy(DefaultCookiePolicy(allowed_domains=[]))  # it keeps no cookie, so a page changes no page a test asks for later
    return client


def page(client, path: str, status: int = 200) -> str:
    response = client.get(path)
    assert response.status_code == status, (path, response.status_code)
    return response.text


def words(text: str) -> str:
    """What a page, or a piece of one, says to a reader. Tags are left out, and so is the frame around a whole page."""
    if "<main" in text:
        text = text[text.index("<main"):text.index("</main>")]
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", text)).split())


def part(text: str, name: str) -> str:
    """One <section> of a page by the name it has for a screen reader."""
    start = text.index(f'aria-label="{name}"')
    start = text.rindex("<section", 0, start)
    depth, at = 0, start
    for tag in re.finditer(r"<(/?)section\b[^>]*>", text[start:]):
        depth += -1 if tag.group(1) else 1
        if depth == 0:
            at = start + tag.end()
            break
    return text[start:at]


def session_id(client, tag: str | None, route: str) -> str:
    (session,) = [s for s in client.app.state.studio.workspace.sessions if s.tag == tag and s.route == route]
    return session.id
