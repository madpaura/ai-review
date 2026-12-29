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


class Atlassian:
    """Works with Cloud and with Data Center, which differ in paths, paging and sign-in."""

    def __init__(self, cfg: Knowledge, secrets: dict):
        self.cfg = cfg
        self.http = self.client(secrets.get("atlassian_email"), secrets.get("atlassian_token"))
        own = secrets.get("jira_token")
        self.jira_http = self.client(secrets.get("jira_email"), own) if own else self.http

    @staticmethod
    def client(mail: str | None, token: str | None) -> httpx.Client:
        auth = {"Authorization": basic(mail, token) if mail else f"Bearer {token}"} if token else {}
        return net.client(timeout=30, headers={"Accept": "application/json", **auth})

    def get(self, url: str, http: httpx.Client | None = None, **params) -> dict:
        r = (http or self.http).get(url, params=params or None)
        if r.status_code >= 300:  # a redirect here leads to a sign-in page
            raise RuntimeError(f"{url.split('?')[0]} returned {r.status_code}: {r.text[:200]}")
        return r.json()

    def check_confluence(self) -> str:
        base = self.cfg.confluence_url.rstrip("/")
        if not self.cfg.confluence_spaces:
            raise RuntimeError("no spaces are listed, so nothing would be read")
        for key in self.cfg.confluence_spaces:
            if httpx.URL(base).host.endswith(".atlassian.net"):
                if not self.get(f"{base}/api/v2/spaces", keys=key)["results"]:
                    raise RuntimeError(f"space {key} was not found, or this login cannot see it")
            else:
                self.get(f"{base}/rest/api/space/{quote(key, safe='')}")
        return f"Connected. Can read {', '.join(self.cfg.confluence_spaces)}."

    def check_jira(self) -> str:
        base = self.cfg.jira_url.rstrip("/")
        who = self.get(f"{base}/rest/api/2/myself", self.jira_http).get("displayName", "this account")
        if not self.cfg.jira_jql:
            return f"Connected as {who}. Linked tickets are read. No query is set, so no issues go into the wiki."
        path = "search/jql" if httpx.URL(base).host.endswith(".atlassian.net") else "search"
        found = self.get(f"{base}/rest/api/2/{path}", self.jira_http, jql=self.cfg.jira_jql, fields="summary", maxResults=1)["issues"]
        return f"Connected as {who}. The query {'works' if found else 'is valid but finds no issues'}."

    def confluence(self) -> list[Doc]:
        base, out = self.cfg.confluence_url.rstrip("/"), []
        cloud = httpx.URL(base).host.endswith(".atlassian.net") if base else False
        for key in self.cfg.confluence_spaces if base else ():
            if cloud:
                spaces = self.get(f"{base}/api/v2/spaces", keys=key)["results"]
                if not spaces:
                    raise RuntimeError(f"Confluence space {key} was not found")
                url, params = f"{base}/api/v2/spaces/{spaces[0]['id']}/pages", {"body-format": "storage", "limit": 100}
            else:
                url, params = f"{base}/rest/api/content", {"spaceKey": key, "expand": "body.storage", "limit": 50}
            while url and len(out) < self.cfg.max_documents:
                d = self.get(url, **params)
                for p in d["results"]:
                    text = html_text(p.get("body", {}).get("storage", {}).get("value", ""))
                    if text:
                        out.append(Doc("confluence", str(p["id"]), p["title"], text, base + p.get("_links", {}).get("webui", "")))
                nxt = d.get("_links", {}).get("next")
                url, params = str(httpx.URL(base).join(nxt)) if nxt else "", {}
        return out[: self.cfg.max_documents]

    def _issue(self, i: dict) -> Doc:
        f = i["fields"]
        return Doc("jira", i["key"], f"{i['key']} {f.get('summary') or ''}", f"Status: {(f.get('status') or {}).get('name', '')}\n\n{f.get('description') or ''}",
                   f"{self.cfg.jira_url.rstrip('/')}/browse/{i['key']}")

    def jira(self) -> list[Doc]:
        base, out = self.cfg.jira_url.rstrip("/"), []
        if not base or not self.cfg.jira_jql:
            return out
        ask = {"jql": self.cfg.jira_jql, "fields": "summary,description,status", "maxResults": 100}
        if httpx.URL(base).host.endswith(".atlassian.net"):
            token = None
            while len(out) < self.cfg.max_documents:
                d = self.get(f"{base}/rest/api/2/search/jql", self.jira_http, **ask, **({"nextPageToken": token} if token else {}))
                out += [self._issue(i) for i in d["issues"]]
                token = d.get("nextPageToken")
                if not token:
                    break
        else:
            while len(out) < self.cfg.max_documents:
                d = self.get(f"{base}/rest/api/2/search", self.jira_http, **ask, startAt=len(out))
                out += [self._issue(i) for i in d["issues"]]
                if not d["issues"] or len(out) >= d.get("total", 0):
                    break
        return out[: self.cfg.max_documents]

    def ticket(self, key: str) -> Doc | None:
        if not self.cfg.jira_url or not TICKET.fullmatch(key):
            return None
        r = self.jira_http.get(f"{self.cfg.jira_url.rstrip('/')}/rest/api/2/issue/{key}", params={"fields": "summary,description,status"})
        return self._issue(r.json()) if r.status_code == 200 else None
