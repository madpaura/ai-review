"""Serves the dashboard's own files, which are in web/."""
from __future__ import annotations

import hashlib
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse

WEB = Path(__file__).resolve().parent / "web"
SERVED = {".js", ".css", ".woff2", ".txt"}

router = APIRouter()
current = ""  # the version of the page given out last


def version() -> str:
    """Changes with every change to a file, so an edit shows after a reload."""
    files = sorted(f for f in WEB.rglob("*") if f.suffix in SERVED)
    stats = [(str(f), (s := f.stat()).st_mtime_ns, s.st_size) for f in files]
    return hashlib.sha256(repr(stats).encode()).hexdigest()[:12]


@router.get("/")
def home():
    """The page asks for its files under /web/<version>/, so a browser keeps them until one changes."""
    global current
    current = version()
    # The files import each other. Naming all of them here lets the browser fetch them at once, not level by level.
    scripts = "\n    ".join(f'<link rel="modulepreload" href="/web/{f.relative_to(WEB).as_posix()}">' for f in sorted(WEB.rglob("*.js")))
    page = (WEB / "index.html").read_text().replace("<!-- scripts -->", scripts)
    return HTMLResponse(page.replace("/web/", f"/web/{current}/"), headers={"Cache-Control": "no-cache"})


@router.get("/web/{asked}/{path:path}")
def file(asked: str, path: str):
    found = (WEB / path).resolve()
    if not found.is_relative_to(WEB) or found.suffix not in SERVED or not found.is_file():
        raise HTTPException(404)
    # A page from before an update can still ask for the old version. It gets today's file, but must not keep it.
    keep = "public, max-age=31536000, immutable" if asked == current else "no-cache"
    return FileResponse(found, headers={"Cache-Control": keep})
