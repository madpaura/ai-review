"""The dashboard's files: they fit together, all of them are served, and nothing else is."""
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ai_review import api, web_files

WEB = web_files.WEB
OWN = sorted(f for f in WEB.rglob("*.js") if "vendor" not in f.parts)
IMPORT = re.compile(r'^import\s+(?:\{([^}]*)\}|(\w+))\s+from\s+"([^"]+)";', re.M)
EXPORT = re.compile(r"^export (?:async )?(?:function|const|let|class) (\w+)", re.M)
KINDS = {".js": "javascript", ".css": "css", ".woff2": "font", ".txt": "text/plain"}


@pytest.fixture
def c():
    with TestClient(api.app) as c:
        yield c


@pytest.mark.parametrize("file", OWN, ids=lambda f: f.relative_to(WEB).as_posix())
def test_imports_exist(file):
    text = file.read_text()
    found = IMPORT.findall(text)
    assert len(found) == len(re.findall(r"^import\b", text, re.M)), "an import is written in another way"
    for names, default, source in found:
        target = (file.parent / source).resolve()
        assert target.is_file(), source
        if default:
            assert "export default" in target.read_text(), source
        wanted = {n.split(" as ")[0].strip() for n in names.split(",") if n.strip()}
        assert wanted <= set(EXPORT.findall(target.read_text())), source


def test_folders_depend_in_one_direction():
    for file in OWN:
        folder = file.relative_to(WEB).parts[0]
        used = {(file.parent / s).resolve().relative_to(WEB).parts[0] for _, _, s in IMPORT.findall(file.read_text())}
        if folder == "lib":
            assert used <= {"lib", "vendor"}, file
        if folder == "components":
            assert "pages" not in used, file


def test_every_script_and_stylesheet_is_used():
    page = (WEB / "index.html").read_text()
    styles = re.findall(r'<link rel="stylesheet" href="/web/([^"]+)">', page)
    assert sorted(styles) == sorted(f.relative_to(WEB).as_posix() for f in WEB.rglob("*.css"))
    used, left = set(), [WEB / "app.js"]
    while left:
        file = left.pop()
        if file not in used:
            used.add(file)
            left += [(file.parent / s).resolve() for _, _, s in IMPORT.findall(file.read_text())]
    assert used == set(WEB.rglob("*.js"))


def test_the_page_names_files_that_are_served_and_kept(c):
    page = c.get("/")
    assert "font-src 'self'" in page.headers["content-security-policy"] and page.headers["cache-control"] == "no-cache"
    addresses = set(re.findall(r'(?:href|src)="(/web/[^"]+)"', page.text))
    assert len(addresses) == len([*WEB.rglob("*.js"), *WEB.rglob("*.css"), *WEB.rglob("*.woff2")])
    for address in addresses:
        r = c.get(address)
        assert r.status_code == 200 and KINDS[Path(address).suffix] in r.headers["content-type"], address
        assert "immutable" in r.headers["cache-control"], address


def test_an_update_gives_the_files_new_addresses(c, monkeypatch):
    before = re.search(r'src="(/web/\w+/app.js)"', c.get("/").text)[1]
    monkeypatch.setattr(web_files, "version", lambda: "after")
    assert 'src="/web/after/app.js"' in c.get("/").text
    assert "immutable" in c.get("/web/after/app.js").headers["cache-control"]
    assert c.get(before).headers["cache-control"] == "no-cache"  # a page from before the update


@pytest.mark.parametrize("path", ["README.md", "index.html", "", "app", "nope.js", ".prettierrc.json", "..%2Fapi.py", "%2e%2e/%2e%2e/pyproject.toml", "%2Fetc%2Fhosts.txt"])
def test_nothing_else_is_served(c, path):
    assert c.get(f"/web/x/{path}").status_code == 404
