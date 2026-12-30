"""What the rest of the system needs from a Git host."""
from __future__ import annotations

import base64
import time
from dataclasses import dataclass, field

from .. import net

MARK = "<!-- ai-review -->"  # on every comment we write, so we never answer ourselves


@dataclass
class Event:
    kind: str  # opened | updated | closed | comment
    number: int
    merged: bool = False
    author: str = ""
    trusted: bool = False  # the author belongs to the repository
    text: str = ""
    comment_id: str = ""
    root_id: str = ""  # first comment of the thread
    inline: bool = False


@dataclass
class PR:
    number: int
    title: str
    body: str
    author: str
    url: str
    head_sha: str
    head_ref: str
    base_ref: str
    draft: bool = False
    fork: bool = False
    state: str = "open"
    fork_url: str = ""


@dataclass
class Inline:
    path: str
    line: int
    end_line: int
    body: str
    suggestion: str | None = None
    original: list[str] = field(default_factory=list)
    changed: bool = True  # False for a line that the diff shows but the change did not touch


@dataclass
class Message:
    author: str
    text: str
    ours: bool


class Provider:
    api = ""
    supports_suggestions = False

    def __init__(self, repo: str, secrets: dict, api_url: str = ""):
        self.repo, self.secrets = repo, secrets
        self.api = (api_url or self.api).rstrip("/")
        self.http = net.client(timeout=30, headers=self.headers(), follow_redirects=False)

    # -- transport
    def headers(self) -> dict:
        token = self.secrets.get("token")
        return {"Authorization": f"Bearer {token}"} if token else {}

    def call(self, method: str, path: str, ok_missing: bool = False, **kw):
        url = path if path.startswith("http") else self.api + path
        for attempt in range(4):
            r = self.http.request(method, url, **kw)
            # A POST may have worked before a 5xx, so only repeat it when it was refused outright.
            again = r.status_code == 429 or (r.status_code >= 500 and method != "POST")
            if not again or attempt == 3:
                break
            time.sleep(min(float(r.headers.get("retry-after") or 2 ** attempt), 60))
        if r.status_code == 404 and ok_missing:
            return None
        if r.status_code >= 400:
            raise ProviderError(f"{method} {url.split('?')[0]} returned {r.status_code}: {r.text[:300]}", r.status_code)
        return r.json() if r.content else {}

    # -- git
    def clone_url(self) -> str: raise NotImplementedError
    def git_header(self) -> str:
        return "Authorization: Bearer " + self.secrets.get("token", "")
    def head_source(self, pr: PR) -> tuple[str, str]:
        """(url, ref) to fetch the pull request's head from."""
        raise NotImplementedError

    # -- pull requests
    @staticmethod
    def parse(headers: dict, body: dict) -> Event | None: raise NotImplementedError
    def get_pr(self, number: int) -> PR: raise NotImplementedError
    def post_inline(self, pr: PR, items: list[Inline]) -> list[str]: raise NotImplementedError
    def comment(self, number: int, body: str, existing: str = "") -> str: raise NotImplementedError
    def reply(self, ev: Event, body: str) -> None: raise NotImplementedError
    def thread(self, ev: Event) -> list[Message]: raise NotImplementedError
    def fixed(self, number: int, comment_id: str, body: str) -> None: raise NotImplementedError
    def describe(self, number: int, title: str, body: str) -> None: raise NotImplementedError
    def likes(self, number: int, comment_ids: list[str], maintainers: set[str]) -> dict[str, list[str]]:
        """Who liked each of our comments, team members only. Empty where the host offers no way to read likes."""
        return {}
    def status(self, sha: str, state: str, text: str, url: str) -> None: raise NotImplementedError


class Silent:
    """A host that is only read. Everything we would write there is left out."""

    def __init__(self, host: Provider):
        self._host = host

    def __getattr__(self, name: str):
        return getattr(self._host, name)

    def post_inline(self, pr: PR, items: list[Inline]) -> list[str]: return [""] * len(items)
    def comment(self, number: int, body: str, existing: str = "") -> str: return existing
    def reply(self, ev: Event, body: str) -> None: pass
    def fixed(self, number: int, comment_id: str, body: str) -> None: pass
    def describe(self, number: int, title: str, body: str) -> None: pass
    def status(self, sha: str, state: str, text: str, url: str) -> None: pass


class ProviderError(RuntimeError):
    def __init__(self, text: str, status: int = 0):
        super().__init__(text)
        self.status = status


def basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


def diff_block(i: Inline) -> str:
    """Suggested change for hosts without one-click suggestions."""
    new = i.suggestion.split("\n") if i.suggestion else []
    return "```diff\n" + "\n".join([*("-" + x for x in i.original), *("+" + x for x in new)]) + "\n```"
