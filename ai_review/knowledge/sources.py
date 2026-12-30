"""Raw documents for the wiki: uploads, Confluence and Jira."""
from __future__ import annotations

import io
import re
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass, field
from itertools import islice
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from .. import jobs, net
from ..pace import Pace
from ..providers.base import basic
from ..schema import Knowledge
from . import drawio

TICKET = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d+)\b")
MAX_UPLOAD = 25 * 1024 * 1024


@dataclass
class Doc:
    kind: str
    external_id: str
    title: str
    text: str
    url: str = ""
    trail: list[str] = field(default_factory=list)  # what it lies under, outermost first
    pictures: list[dict] = field(default_factory=list)  # for each [[image]] in the text: id, v(ersion), name and url
    note: str = ""  # what could not be read


def html_text(html: str | BeautifulSoup) -> str:
    soup = BeautifulSoup(html, "html.parser") if isinstance(html, str) else html
    for t in soup(["script", "style"]):
        t.decompose()
    for level in range(1, 7):
        for h in soup.find_all(f"h{level}"):
            h.insert_before("\n" + "#" * level + " ")
    for li in soup.find_all("li"):
        li.insert_before("\n- ")
    for row in soup.find_all("tr"):
        row.insert_after("\n")
        for cell in row.find_all(["td", "th"]):
            cell.insert_after(" | ")
    for t in soup.find_all(["p", "h1", "h2", "h3", "h4", "h5", "h6", "div", "br", "pre"]):
        t.insert_after("\n")
    return re.sub(r"\n\s*\n+", "\n\n", soup.get_text()).strip()


def read_upload(name: str, data: bytes) -> Doc:
    ext = PurePosixPath(name).suffix.lower()
    if ext == ".pdf":
        from pypdf import PdfReader
        text = "\n\n".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(data)).pages)
    elif ext == ".docx":
        import docx
        d = docx.Document(io.BytesIO(data))
        parts = [("#" * int(p.style.name[-1]) + " " if re.fullmatch(r"Heading [1-6]", p.style.name or "") else "") + p.text for p in d.paragraphs]
        parts += [" | ".join(c.text for c in row.cells) for t in d.tables for row in t.rows]
        text = "\n".join(parts)
    elif ext in (".html", ".htm"):
        text = html_text(data.decode("utf-8", "replace"))
    elif ext in (".drawio", ".xml", ".svg"):
        text = drawio.to_text(data, PurePosixPath(name).stem) or (svg_text(data) if ext == ".svg" else "")
        if not text:
            raise ValueError("this file holds no draw.io diagram")
    elif ext in (".md", ".txt", ".rst", ".adoc", ".csv", ".json", ".yaml", ".yml", ""):
        text = data.decode("utf-8", "replace")
    else:
        raise ValueError(f"cannot read {ext} files; use PDF, Word (.docx), draw.io, HTML, Markdown or text")
    if not text.strip():
        raise ValueError("no text found; a scanned PDF needs text recognition first")
    return Doc("upload", name[:300], PurePosixPath(name).stem.replace("_", " ").replace("-", " "), text)


class SignInRefused(RuntimeError):
    pass


class Refused(RuntimeError):
    """The server did not accept the question, such as a query with an unknown field."""


class NotThere(RuntimeError):
    pass


# Pages people copy the address from. What comes before them is the site.
PAGES = {"confluence": r"/(display|pages|spaces|dashboard|login|index|collector|homepage|x|rest|plugins)\b", "jira": r"/(browse|secure|projects|issues|login|plugins|rest|servicedesk|jira/(software|core|servicedesk|your-work|dashboards|projects|for-you)|software|default)\b"}


def site_of(url: str, product: str) -> str:
    """The address of the site, whichever of its pages was entered."""
    url = url.strip()
    if not url:
        return ""
    u = httpx.URL(url)
    if u.host.endswith(".atlassian.net"):
        return f"https://{u.host}" + ("/wiki" if product == "confluence" else "")
    path = re.split(PAGES[product], u.path, maxsplit=1)[0].rstrip("/")
    return f"{u.scheme}://{u.netloc.decode()}{path}"


def problem(r: httpx.Response) -> str:
    """What Atlassian says went wrong, without the wrapping."""
    try:
        d = r.json()
        said = "; ".join([*d.get("errorMessages", []), *map(str, (d.get("errors") or {}).values())] if isinstance(d.get("errors"), dict | None) else []) or d.get("message") or ""
    except (ValueError, AttributeError, TypeError):
        said = ""
    return str(said or r.text)[:300]


class Site:
    """One Confluence or Jira. Cloud and Data Center differ in how they sign in, so the ways that fit are tried in turn."""

    def __init__(self, product: str, url: str, user: str | None, token: str | None, per_minute: int = 300, patience: float = 20):
        self.product, self.name = product, product.capitalize()
        self.url = site_of(url, product)
        self.user, self.token = (user or "").strip(), (token or "").strip()
        self.cloud = bool(self.url) and httpx.URL(self.url).host.endswith(".atlassian.net")
        self.http = net.client(timeout=30, headers={"Accept": "application/json"})
        self.way: tuple[str, dict] | None = None  # the address and header that worked
        self.pace = Pace(self.name, self.url, per_minute, patience)

    def ways(self):
        """(address, header) pairs. The token only goes to this site, or for Cloud to Atlassian's own gateway."""
        if not self.token:
            yield self.url, {}
        elif self.cloud:
            login = {"Authorization": basic(self.user, self.token)}
            yield self.url, login
            if gate := self.gateway():  # tokens with scopes work only there
                yield gate, login
        else:
            yield self.url, {"Authorization": f"Bearer {self.token}"}  # a personal access token
            if self.user:
                yield self.url, {"Authorization": basic(self.user, self.token)}  # a user name with its password

    def gateway(self) -> str:
        try:
            r = self.http.get(f"https://{httpx.URL(self.url).host}/_edge/tenant_info")
            cid = r.json().get("cloudId", "") if r.status_code == 200 else ""
        except (httpx.HTTPError, ValueError, AttributeError):
            return ""
        return f"https://api.atlassian.com/ex/{self.product}/{cid}" + ("/wiki" if self.product == "confluence" else "") if re.fullmatch(r"[\w-]+", cid) else ""

    def get(self, path: str, missing_ok: bool = False, **params) -> dict | None:
        if self.cloud and self.token and not self.user:
            raise SignInRefused(f"{self.name} Cloud needs the email of the Atlassian account that made the token. Enter it next to the token.")
        r = None
        for base, login in [self.way] if self.way else self.ways():
            got = self.pace.send(lambda base=base, login=login: self.http.get(base + path, params=params or None, headers=login))
            if r is None or got.status_code not in (401, 403):
                r = got
            if got.status_code not in (401, 403):
                self.way = (base, login)
                break
        if missing_ok and r.status_code == 404:
            return None
        if r.status_code == 401 or (r.status_code == 403 and not self.way):
            raise SignInRefused(self.refused(r))
        if 300 <= r.status_code < 400:  # to a sign-in page, or to the address it moved to
            to = httpx.URL(self.url).join(r.headers.get("location", ""))
            raise RuntimeError(f"{self.name} sent us on to {to.scheme}://{to.netloc.decode()}{to.path}. If that is a sign-in page, a single sign-on service stands in front of {self.name} and must let API calls to {self.url}/rest/ through. If not, enter that address.")
        if r.status_code >= 300:
            kind = {400: Refused, 404: NotThere}.get(r.status_code, RuntimeError)
            raise kind(f"{self.name} answered {r.status_code} to {path.split('?')[0]}: {problem(r)}")
        try:
            return r.json()
        except ValueError:
            raise RuntimeError(f"{self.name} answered with a web page instead of data. Check the address. If it is right, a single sign-on service stands in front of it and must let API calls to {self.url}/rest/ through.") from None

    def download(self, path: str) -> bytes:
        """An attachment. The token stays with this site, wherever it sends us."""
        if not path.startswith("/"):
            raise RuntimeError("the attachment has no address on this server")
        if not self.way:
            self.get("/api/v2/spaces" if self.cloud and self.product == "confluence" else "/rest/api/space" if self.product == "confluence" else "/rest/api/2/myself", **({"limit": 1} if self.product == "confluence" else {}))
        base, login = self.way
        url, home = httpx.URL(base + path), httpx.URL(base)
        for _ in range(5):
            own = (url.scheme, url.host, url.port) == (home.scheme, home.host, home.port)
            if not own and not (self.cloud and url.scheme == "https" and url.host.endswith((".atlassian.com", ".atlassian.net"))):
                break
            ask = self.http.build_request("GET", url, headers={"Accept": "*/*", **(login if own else {})})
            with closing(self.pace.send(lambda ask=ask: self.http.send(ask, stream=True))) as r:
                if 300 <= r.status_code < 400 and r.headers.get("location"):
                    url = url.join(r.headers["location"])
                    if re.search(r"/log-?in\b|permissionViolation", url.path, re.I):
                        break
                    continue
                if r.status_code != 200:
                    raise RuntimeError(f"{self.name} answered {r.status_code} for the attachment")
                data = b""
                for part in r.iter_bytes():
                    data += part
                    if len(data) > MAX_UPLOAD:
                        raise RuntimeError("the attachment is over 25 MB")
                return data
        raise RuntimeError(f"{self.name} asked to sign in for the attachment. {'Jira before 8.17' if self.product == 'jira' else 'Confluence before 7.13'} does not let personal access tokens read attachments")

    def refused(self, r: httpx.Response) -> str:
        browser = "It works in your browser because you are signed in there."
        why = r.headers.get("x-seraph-loginreason") or r.headers.get("x-authentication-denied-reason") or ""
        said = f" The server said: {r.status_code} {' '.join(r.text.split())[:160]}" + (f" ({why[:80]})" if why else "")
        if not self.token:
            return f"No {self.name} token is saved, and {self.name} does not answer without one. {browser}{said}"
        if self.cloud:
            return f"{self.name} refused the email and token. Check that the email is the one of the account that made the token at id.atlassian.com, that the token has not expired, and, if it has scopes, that it can read {self.name}.{said}"
        where = "8.14" if self.product == "jira" else "7.9"
        return (f"{self.name} refused the token{', also as a password for ' + self.user if self.user else ''}. {browser} Make a personal access token in {self.name} itself (your profile picture, Settings or Profile, Personal Access Tokens). "
                f"A token from {'Confluence' if self.product == 'jira' else 'Jira'}, Bitbucket or id.atlassian.com does not work here. Versions before {where} have no such tokens: enter a user name and its password.{said}")


class Missing(RuntimeError):
    pass


@dataclass
class Node:
    """One row of the Confluence or Jira tree."""
    id: str
    title: str
    type: str  # space | page | folder | project | group | query, or the issue's type
    below: bool | None = None  # whether something lies under it; None if the server does not say
    url: str = ""
    page: bool = False  # has text of its own
    raw: dict | None = None

    def view(self) -> dict:
        return {"id": self.id, "title": self.title, "type": self.type, "below": self.below is not False, "url": self.url, "page": self.page}


NODE = {"confluence": re.compile(r"space:[^/\s]{1,255}|folder:\d+|\d+"), "jira": re.compile(r"(project:|loose:)?[A-Z][A-Z0-9_]*(-\d+)?|query:.{1,600}", re.S)}
BRIEF = "summary,issuetype,status,subtasks"
WHOLE = BRIEF + ",description,attachment"
PICTURE = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")
SHOWN = 1000  # rows under one node in the dashboard


class Atlassian:
    """Works with Cloud and with Data Center, which differ in paths and paging."""

    def __init__(self, cfg: Knowledge, secrets: dict, patience: float = 20):
        """`patience` is how many seconds it may wait for a server that takes no more requests for now."""
        self.cfg = cfg
        self.wiki, self.tracker = (Site(x, url, secrets.get(f"{x}_email"), secrets.get(f"{x}_token"), rate, patience)
                                   for x, url, rate in (("confluence", cfg.confluence_url, cfg.confluence_rate), ("jira", cfg.jira_url, cfg.jira_rate)))
        self.no_epics = False

    def site(self, kind: str) -> Site:
        return self.wiki if kind == "confluence" else self.tracker

    def check_confluence(self) -> str:
        n = len(self.children("confluence", "", limit=SHOWN)[0])
        if not n:
            raise RuntimeError("Signed in, but this login sees no spaces.")
        return f"Connected. {n}{' or more' if n >= SHOWN else ''} space{'' if n == 1 else 's'} can be read."

    def check_jira(self) -> str:
        return f"Connected as {self.tracker.get('/rest/api/2/myself').get('displayName', 'this account')}."

    # -- the tree
    def children(self, kind: str, node: str, full: bool = False, limit: int = SHOWN) -> tuple[list[Node], bool]:
        """What lies directly under a node, the top being "". Also says whether there is more than `limit`. `full` brings the text along."""
        rows = list(islice(self._pages(node, full) if kind == "confluence" else self._issues(node, full), limit + 1))
        return rows[:limit], len(rows) > limit

    def every(self, c: Site, path: str, **params) -> Iterator[dict]:
        """All rows of a Confluence list. The next page's path starts at the site: Cloud counts /wiki in, Data Center leaves its context path out."""
        while path:
            d = c.get(path, **params)
            yield from d["results"]
            nxt = httpx.URL(d.get("_links", {}).get("next") or "").raw_path.decode()
            path, params = nxt.removeprefix("/wiki") if c.cloud else nxt, {}
            path = "" if path == "/" else path

    def _pages(self, node: str, full: bool) -> Iterator[Node]:
        c, (what, _, key) = self.wiki, node.partition(":")
        if not node:
            for s in self.every(c, "/api/v2/spaces", limit=250) if c.cloud else self.every(c, "/rest/api/space", type="global", limit=100):
                if s.get("type") != "personal":
                    yield Node(f"space:{s['key']}", s.get("name") or s["key"], "space", None, c.url + s.get("_links", {}).get("webui", ""))
            return
        if c.cloud:
            if what == "space":
                found = c.get("/api/v2/spaces", keys=key)["results"]
                if not found:
                    raise Missing(f"Space {key} was not found, or this login cannot see it.")
                path, params = f"/api/v2/spaces/{found[0]['id']}/pages", {"depth": "root", "limit": 100}
            else:
                path, params = f"/api/v2/{'folders' if what == 'folder' else 'pages'}/{key or node}/direct-children", {"limit": 100}
            for p in self.every(c, path, **params):
                kind = p.get("type", "page")
                if kind == "folder":
                    yield Node(f"folder:{p['id']}", p["title"], "folder")
                elif kind == "page":
                    yield self.one("confluence", str(p["id"])) if full else self._page(p)
            return
        path = f"/rest/api/space/{quote(key, safe='')}/content/page" if what == "space" else f"/rest/api/content/{node}/child/page"
        params = {"depth": "root"} if what == "space" else {}
        for p in self.every(c, path, **params, limit=50 if full else 200, expand="children.page" + (",children.attachment,body.storage" if full else "")):
            yield self._page(p)

    def _page(self, p: dict) -> Node:
        under = (p.get("children") or {}).get("page")
        links = p.get("_links", {})
        url = links.get("webui") or f"/pages/viewpage.action?pageId={p['id']}"
        return Node(str(p["id"]), p["title"], "page", (under.get("size", 1) > 0) if isinstance(under, dict) else None, self.wiki.url + url, True, p)

    def search(self, jql: str, fields: str) -> Iterator[dict]:
        j, ask = self.tracker, {"jql": jql, "fields": fields, "maxResults": 100}
        start, token = 0, None
        while True:
            d = j.get("/rest/api/2/search/jql", **ask, **({"nextPageToken": token} if token else {})) if j.cloud else j.get("/rest/api/2/search", **ask, startAt=start)
            yield from d["issues"]
            start, token = start + len(d["issues"]), d.get("nextPageToken")
            if not d["issues"] or (not token if j.cloud else start >= d.get("total", 0)):
                return

    def _issues(self, node: str, full: bool) -> Iterator[Node]:
        j, fields, (what, _, key) = self.tracker, WHOLE if full else BRIEF, node.partition(":")
        if not node:
            start = 0
            while True:
                d = j.get("/rest/api/2/project/search", startAt=start, maxResults=50) if j.cloud else j.get("/rest/api/2/project")
                rows = d["values"] if j.cloud else d
                for p in sorted(rows, key=lambda p: p["name"].lower()):
                    yield Node(f"project:{p['key']}", f"{p['name']} ({p['key']})", "project", True, f"{j.url}/browse/{p['key']}")
                start += len(rows)
                if not j.cloud or d.get("isLast", True):
                    return
        if what == "query":
            yield from (self._issue(i) for i in self.search(key, fields))
            return
        if what in ("project", "loose"):
            loose = f'project = "{key}" AND issuetype in standardIssueTypes() AND issuetype != Epic AND {"parent" if j.cloud else chr(34) + "Epic Link" + chr(34)} is EMPTY ORDER BY key'
            if what == "loose":
                yield from (self._issue(i) for i in self.search(loose, fields))
                return
            try:
                epics = 0
                for i in self.search(f'project = "{key}" AND issuetype = Epic ORDER BY key', fields):
                    epics += 1
                    yield self._issue(i, epic=True)
                if epics:
                    yield Node(f"loose:{key}", "Issues without an epic", "group", True)
                    return
            except Refused:  # this Jira has no epics
                self.no_epics = True
            yield from (self._issue(i) for i in self.search(f'project = "{key}" AND issuetype in standardIssueTypes() ORDER BY key', fields))
            return
        try:
            rows = list(self.search(f"parent = {node} ORDER BY key" if j.cloud or self.no_epics else f'"Epic Link" = {node} OR parent = {node} ORDER BY key', fields))
        except Refused:
            if j.cloud or self.no_epics:
                raise
            self.no_epics = True
            rows = list(self.search(f"parent = {node} ORDER BY key", fields))
        yield from (self._issue(i) for i in rows)

    def _issue(self, i: dict, epic: bool = False) -> Node:
        f = i["fields"]
        kind = f.get("issuetype") or {}
        epic = epic or kind.get("name") == "Epic"
        return Node(i["key"], f"{i['key']} {f.get('summary') or ''}".strip(), kind.get("name") or "issue", True if epic else False if kind.get("subtask") else bool(f["subtasks"]) if "subtasks" in f else None,
                    f"{self.tracker.url}/browse/{i['key']}", True, i)

    def one(self, kind: str, node: str) -> Node | None:
        """A page or issue with its text. None if it is gone."""
        if kind == "jira":
            got = self.tracker.get(f"/rest/api/2/issue/{node}", missing_ok=True, fields=WHOLE)
            return self._issue(got) if got else None
        c = self.wiki
        got = c.get(f"/api/v2/pages/{node}", missing_ok=True, **{"body-format": "storage"}) if c.cloud else c.get(f"/rest/api/content/{node}", missing_ok=True, expand="body.storage,children.page,children.attachment")
        return self._page(got) if got else None

    # -- the text
    def doc(self, kind: str, n: Node, trail: list[str]) -> Doc:
        return self._page_doc(n, trail) if kind == "confluence" else self._issue_doc(n, trail)

    def _files(self, page: str) -> dict[str, dict]:
        """A page's attachments by name: id, version, type and where to get them. Empty if the page is out of reach."""
        try:
            return self._list_files(page)
        except (Refused, NotThere):
            return {}

    def _list_files(self, page: str) -> dict[str, dict]:
        c, out = self.wiki, {}
        rows = self.every(c, f"/api/v2/pages/{page}/attachments", limit=100) if c.cloud else self.every(c, f"/rest/api/content/{page}/child/attachment", limit=100, expand="version")
        for a in rows:
            url = f"/rest/api/content/{page}/child/attachment/{a['id']}/download" if c.cloud else a.get("_links", {}).get("download", "")
            out[a["title"]] = {"id": str(a["id"]), "v": int((a.get("version") or {}).get("number") or 1), "name": a["title"], "url": url,
                               "type": a.get("mediaType") or (a.get("metadata") or {}).get("mediaType") or ""}
        return out

    def _page_doc(self, n: Node, trail: list[str]) -> Doc:
        html = ((n.raw or {}).get("body") or {}).get("storage", {}).get("value", "")
        soup, page = BeautifulSoup(html, "html.parser"), Parts(self, "confluence")
        held = ((n.raw or {}).get("children") or {}).get("attachment") or {}
        files = {n.id: {} if held.get("size") == 0 else self._files(n.id)}  # half of all requests, if most pages have none
        used: set[str] = set()
        for m in soup.find_all("ac:structured-macro"):
            name = m.get("ac:name", "")
            if name not in ("drawio", "drawio-sketch", "inc-drawio", "gliffy"):
                continue
            has = {p.get("ac:name", ""): p.get_text().strip() for p in m.find_all("ac:parameter", recursive=False)}
            home = next((has[k] for k in ("pageId", "contentId") if name == "inc-drawio" and has.get(k, "").isdigit()), n.id)
            if home not in files:
                files[home] = self._files(home)
            title = next((has[k] for k in ("diagramName", "attachment", "diagramDisplayName", "name") if has.get(k)), "diagram")
            there = files[home]
            f = next((there[x] for x in (title, f"{title}.drawio", f"{title}.xml") if x in there), None)
            still = next((there[x] for x in (f"{title}.png", f"{title}.drawio.png") if x in there), None)
            used |= {x["name"] for x in (f, still) if x}
            m.replace_with(f"\n\n{page.diagram(f, title, still) if name != 'gliffy' else page.picture(still, title)}\n\n")
        for im in soup.find_all("ac:image"):
            ref = im.find("ri:attachment")
            f = files[n.id].get(ref.get("ri:filename", "")) if ref and not ref.find("ri:page") else None
            if f:
                used.add(f["name"])
                im.replace_with(f"\n\n{page.file(f)}\n\n")
        text = html_text(soup)
        # Diagrams that are attached but not shown. Names with a tilde are draw.io's own drafts and backups.
        for f in files[n.id].values():
            if f["name"] not in used and not f["name"].startswith("~") and ("mxfile" in f["type"] or f["name"].lower().endswith((".drawio", ".drawio.xml"))):
                text += f"\n\nAttached: {page.diagram(f, f['name'], None)}"
        return Doc("confluence", n.id, n.title, text.strip(), n.url, trail, page.pictures, page.note())

    def _issue_doc(self, n: Node, trail: list[str]) -> Doc:
        f, issue = n.raw["fields"], Parts(self, "jira")
        text = f"Status: {(f.get('status') or {}).get('name', '')}\n\n{f.get('description') or ''}"
        for a in f.get("attachment") or []:
            m = re.search(r"/secure/attachment/\S+$", httpx.URL(a.get("content", "")).raw_path.decode())
            url = f"/rest/api/2/attachment/content/{a['id']}" if self.tracker.cloud else m[0] if m else ""
            shown = issue.file({"id": str(a["id"]), "v": 1, "name": a.get("filename", ""), "url": url, "type": a.get("mimeType", "")})
            text += f"\n\nAttached: {shown}" if shown else ""
        return Doc("jira", n.id, n.title, text, n.url, trail, issue.pictures, issue.note())

    def ticket(self, key: str) -> Doc | None:
        """An issue named in a pull request. Its attachments are left out, to keep reviews quick."""
        if not self.cfg.jira_url or not TICKET.fullmatch(key):
            return None
        got = self.tracker.get(f"/rest/api/2/issue/{key}", missing_ok=True, fields="summary,description,status")
        return self._issue_doc(self._issue(got), []) if got else None

    def download(self, kind: str, url: str) -> bytes:
        return self.site(kind).download(url)


class Parts:
    """The files inside one document. Diagrams become text at once, pictures a mark that the wiki build fills in."""

    def __init__(self, a: Atlassian, kind: str):
        self.a, self.kind, self.pictures, self.bad = a, kind, [], []

    def note(self) -> str:
        return "; ".join(dict.fromkeys(self.bad))[:1500]

    def file(self, f: dict) -> str:
        name = f["name"].lower()
        if "mxfile" in f["type"] or ".drawio" in name:
            return self.diagram(f, f["name"], f if name.endswith(PICTURE) else None)
        if name.endswith(".svg") or "svg" in f["type"]:
            return self.diagram(f, f["name"], None)
        return self.picture(f, f["name"]) if name.endswith(PICTURE) or f["type"].startswith("image/") else ""

    def picture(self, f: dict | None, title: str) -> str:
        if not f:
            return f'[Diagram "{title}", no picture of it is attached]'
        if f["id"] not in {p["id"] for p in self.pictures}:
            self.pictures.append({k: f[k] for k in ("id", "v", "name", "url")})
        return f"[[image {f['id']} {f['v']}]]"

    def diagram(self, f: dict | None, title: str, still: dict | None) -> str:
        """The diagram in words, or the picture that draw.io saved next to it if the diagram itself cannot be read."""
        why = "it is not attached to the page"
        if f:
            try:
                data = self.a.download(self.kind, f["url"])
                if text := drawio.to_text(data, title):
                    return text
                if data.lstrip()[:1] == b"<" and (words := svg_text(data)):
                    return f'Picture "{title}", its words: {words}'
                why = "the file holds no draw.io diagram"
            except SignInRefused:
                raise
            except (RuntimeError, ValueError, httpx.HTTPError) as e:
                why = net.reason(e)
        if still:
            return self.picture(still, title)
        self.bad.append(f"{title}: {why}")
        return f'[Diagram "{title}", could not be read]'


def svg_text(data: bytes) -> str:
    soup = BeautifulSoup(data, "html.parser")
    return ", ".join(dict.fromkeys(x for t in soup.find_all(["text", "title", "desc"]) if (x := " ".join(t.get_text(" ").split()))))


# ---- what was picked -------------------------------------------------------------------------

def included(modes: dict[str, str], node: str, trail: list[str]) -> bool:
    """Whether a page counts as picked. The decision on itself, or else on the nearest thing above it, wins."""
    if node in modes:
        return modes[node] != "none"
    return next((modes[x] == "tree" for x in reversed(trail) if x in modes), False)


def read(a: Atlassian, kind: str, picks: list, limit: int, have: set[str] = frozenset(), save: Callable[[Doc], object] = lambda d: None) -> tuple[dict[str, Doc], dict[str, str], bool]:
    """The documents that these picks name, what is wrong with a pick, and whether the limit cut it short.

    Each goes to `save` as soon as it is read. Those in `have` were read before a stop, so they come back without their text.
    """
    out: dict[str, Doc] = {}
    modes, notes, seen, cut = {p.node: p.mode for p in picks}, {}, set(), False

    def take(n: Node, trail: list[str]) -> None:
        if n.id in out:  # reached in two ways, such as by a query and through its project
            out[n.id].trail = [*(x for x in trail if x not in out[n.id].trail), *out[n.id].trail]
        elif n.id in have and included(modes, n.id, trail):
            out[n.id] = Doc(kind, n.id, n.title, "", trail=trail)
        elif n.page and included(modes, n.id, trail):
            jobs.checkpoint()
            jobs.progress(f"Reading {n.title}", len(out))
            d = out[n.id] = a.doc(kind, n, trail)
            save(d)
            extra = f", {len(d.pictures)} picture{'s' if len(d.pictures) > 1 else ''}" if d.pictures else ""
            jobs.note(f"Read {n.title} ({len(d.text):,} characters{extra})." + (f" Not readable: {d.note}" if d.note else ""), "warning" if d.note else "info")

    def walk(node: str, trail: list[str]) -> None:
        nonlocal cut
        if node in seen:
            return
        seen.add(node)
        query = node.startswith("query:")
        for n in a.children(kind, node, True, limit)[0]:
            if len(out) >= limit:
                cut = True
                return
            above = [*trail, f"project:{n.id.rpartition('-')[0]}"] if query else trail
            take(n, above)
            if n.below is not False and not query and modes.get(n.id, "tree") == "tree":
                walk(n.id, [*trail, n.id])

    for p in picks:
        if p.mode == "none":
            continue
        try:
            if re.fullmatch(r"\d+|[A-Z][A-Z0-9_]*-\d+", p.node):
                n = a.one(kind, p.node)
                if not n:
                    raise Missing("It is gone, or this login cannot see it.")
                take(n, p.trail)
            if p.mode == "tree":
                walk(p.node, [*p.trail, p.node])
        except (Missing, Refused, NotThere) as e:
            notes[p.node] = str(e)[:500]
            jobs.note(f"{p.title or p.node}: {e}", "error")
    return out, notes, cut
