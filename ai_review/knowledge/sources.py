"""Raw documents for the wiki: uploads, Confluence and Jira."""
from __future__ import annotations

import io
import re
from dataclasses import dataclass
from pathlib import PurePosixPath
from urllib.parse import quote

import httpx
from bs4 import BeautifulSoup

from .. import net
from ..providers.base import basic
from ..schema import Knowledge

TICKET = re.compile(r"\b([A-Z][A-Z0-9]{1,9}-\d+)\b")
MAX_UPLOAD = 25 * 1024 * 1024


@dataclass
class Doc:
    kind: str
    external_id: str
    title: str
    text: str
    url: str = ""


def html_text(html: str) -> str:
    soup = BeautifulSoup(html, "html.parser")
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
    elif ext in (".md", ".txt", ".rst", ".adoc", ".csv", ".json", ".yaml", ".yml", ""):
        text = data.decode("utf-8", "replace")
    else:
        raise ValueError(f"cannot read {ext} files; use PDF, Word (.docx), HTML, Markdown or text")
    if not text.strip():
        raise ValueError("no text found; a scanned PDF needs text recognition first")
    return Doc("upload", name[:300], PurePosixPath(name).stem.replace("_", " ").replace("-", " "), text)


class SignInRefused(RuntimeError):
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


class Site:
    """One Confluence or Jira. Cloud and Data Center differ in how they sign in, so the ways that fit are tried in turn."""

    def __init__(self, product: str, url: str, user: str | None, token: str | None):
        self.product, self.name = product, product.capitalize()
        self.url = site_of(url, product)
        self.user, self.token = (user or "").strip(), (token or "").strip()
        self.cloud = bool(self.url) and httpx.URL(self.url).host.endswith(".atlassian.net")
        self.http = net.client(timeout=30, headers={"Accept": "application/json"})
        self.way: tuple[str, dict] | None = None  # the address and header that worked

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
            got = self.http.get(base + path, params=params or None, headers=login)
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
            raise RuntimeError(f"{self.url}{path.split('?')[0]} returned {r.status_code}: {r.text[:200]}")
        try:
            return r.json()
        except ValueError:
            raise RuntimeError(f"{self.name} answered with a web page instead of data. Check the address. If it is right, a single sign-on service stands in front of it and must let API calls to {self.url}/rest/ through.") from None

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


class Atlassian:
    """Works with Cloud and with Data Center, which differ in paths and paging."""

    def __init__(self, cfg: Knowledge, secrets: dict):
        self.cfg = cfg
        self.wiki, self.tracker = (Site(x, url, secrets.get(f"{x}_email"), secrets.get(f"{x}_token")) for x, url in (("confluence", cfg.confluence_url), ("jira", cfg.jira_url)))

    def check_confluence(self) -> str:
        c = self.wiki
        if not self.cfg.confluence_spaces:
            raise RuntimeError("no spaces are listed, so nothing would be read")
        for key in self.cfg.confluence_spaces:
            if not (c.get("/api/v2/spaces", keys=key)["results"] if c.cloud else c.get(f"/rest/api/space/{quote(key, safe='')}", missing_ok=True)):
                raise RuntimeError(f"Signed in, but space {key} was not found, or this login cannot see it.")
        return f"Connected. Can read {', '.join(self.cfg.confluence_spaces)}."

    def check_jira(self) -> str:
        j = self.tracker
        who = j.get("/rest/api/2/myself").get("displayName", "this account")
        if not self.cfg.jira_jql:
            return f"Connected as {who}. Linked tickets are read. No query is set, so no issues go into the wiki."
        found = j.get(f"/rest/api/2/{'search/jql' if j.cloud else 'search'}", jql=self.cfg.jira_jql, fields="summary", maxResults=1)["issues"]
        return f"Connected as {who}. The query {'works' if found else 'is valid but finds no issues'}."

    def confluence(self) -> list[Doc]:
        c, out = self.wiki, []
        for key in self.cfg.confluence_spaces if c.url else ():
            if c.cloud:
                spaces = c.get("/api/v2/spaces", keys=key)["results"]
                if not spaces:
                    raise RuntimeError(f"Confluence space {key} was not found")
                path, params = f"/api/v2/spaces/{spaces[0]['id']}/pages", {"body-format": "storage", "limit": 100}
            else:
                path, params = "/rest/api/content", {"spaceKey": key, "expand": "body.storage", "limit": 50}
            while path and len(out) < self.cfg.max_documents:
                d = c.get(path, **params)
                for p in d["results"]:
                    text = html_text(p.get("body", {}).get("storage", {}).get("value", ""))
                    if text:
                        out.append(Doc("confluence", str(p["id"]), p["title"], text, c.url + p.get("_links", {}).get("webui", "")))
                # The next page's path starts at the site: Cloud counts /wiki in, Data Center leaves its context path out.
                nxt = httpx.URL(d.get("_links", {}).get("next") or "").raw_path.decode()
                path, params = nxt.removeprefix("/wiki") if c.cloud else nxt, {}
                path = "" if path == "/" else path
        return out[: self.cfg.max_documents]

    def _issue(self, i: dict) -> Doc:
        f = i["fields"]
        return Doc("jira", i["key"], f"{i['key']} {f.get('summary') or ''}", f"Status: {(f.get('status') or {}).get('name', '')}\n\n{f.get('description') or ''}",
                   f"{self.tracker.url}/browse/{i['key']}")

    def jira(self) -> list[Doc]:
        j, out = self.tracker, []
        if not j.url or not self.cfg.jira_jql:
            return out
        ask = {"jql": self.cfg.jira_jql, "fields": "summary,description,status", "maxResults": 100}
        if j.cloud:
            token = None
            while len(out) < self.cfg.max_documents:
                d = j.get("/rest/api/2/search/jql", **ask, **({"nextPageToken": token} if token else {}))
                out += [self._issue(i) for i in d["issues"]]
                token = d.get("nextPageToken")
                if not token:
                    break
        else:
            while len(out) < self.cfg.max_documents:
                d = j.get("/rest/api/2/search", **ask, startAt=len(out))
                out += [self._issue(i) for i in d["issues"]]
                if not d["issues"] or len(out) >= d.get("total", 0):
                    break
        return out[: self.cfg.max_documents]

    def ticket(self, key: str) -> Doc | None:
        if not self.cfg.jira_url or not TICKET.fullmatch(key):
            return None
        got = self.tracker.get(f"/rest/api/2/issue/{key}", missing_ok=True, fields="summary,description,status")
        return self._issue(got) if got else None
