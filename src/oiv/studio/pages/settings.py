"""Keys. What the studio needs to ask hosts questions. A key goes in and only its last four characters come out."""
from __future__ import annotations

from fastapi import Depends, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from oiv.home import HomeError
from oiv.studio import words
from oiv.studio.core import Studio, form

# Every key the studio can use, by the name it is kept under: what it is called and what it is for.
KEYS = {"openrouter": ("OpenRouter", "Needed to ask hosts questions and to build references through the router.")}


def add(app: FastAPI, studio: Studio) -> None:
    def show(request: Request, replacing: str = "", failed: str = "", trouble: str = "") -> HTMLResponse:
        """The page. `replacing` is the key that gets a field although it is there, and `failed` the one the trouble is about."""
        now, waiting = studio.taken(request)
        if waiting is not None:
            return waiting
        home = now.library.home
        keys = [{"name": name, "label": label, "what": what, "kept": home.has_key(name), "end": home.key_end(name), "replacing": name == replacing,
                 "trouble": trouble if name == failed else ""} for name, (label, what) in KEYS.items()]
        return studio.page(request, "settings.html", place="settings", title="Keys", status=400 if trouble else 200, keys=keys,
                           config=words.shown(str(studio.config_path)), data=words.shown(str(home.path)))

    def sent(request: Request, fields) -> tuple[str, str, HTMLResponse | None]:
        """The name and the key a form sent, and the page to answer with instead when nothing here uses such a key."""
        now, waiting = studio.taken(request)
        if waiting is None and fields.get("name") not in KEYS:
            waiting = studio.not_found(request, "key", ("/settings", "Keys"))
        return fields.get("name", ""), fields.get("key", ""), waiting

    @app.get("/settings")
    def every(request: Request, replace: str = ""):
        return show(request, replacing=replace)

    @app.post("/settings")
    def save(request: Request, fields=Depends(form)):
        name, key, instead = sent(request, fields)
        if instead is not None:
            return instead
        try:
            studio.home.save_key(name, key)
        except HomeError as error:
            return show(request, replacing=name, failed=name, trouble=words.sentence(error))
        return RedirectResponse("/settings", status_code=303)

    @app.post("/settings/forget")
    def forget(request: Request, fields=Depends(form)):
        name, _, instead = sent(request, fields)
        if instead is not None:
            return instead
        try:
            studio.home.forget_key(name)
        except OSError as error:
            return show(request, failed=name, trouble=f"The key could not be removed ({error.strerror or error}).")
        return RedirectResponse("/settings", status_code=303)
