"""Names for wiki rules, pages and tickets that the model can cite, and the links behind them."""
from __future__ import annotations

import re
from dataclasses import dataclass
from urllib.parse import quote

from sqlalchemy import select

from ..config import settings
from ..db import Source, WikiPage, session


@dataclass
class Ref:
    kind: str  # rule | page | ticket
    title: str
    url: str
    text: str  # what the source says
    origin: tuple[tuple[str, str], ...] = ()  # documents a page was written from: title and address


def rule_ids(p: WikiPage) -> list[tuple[str, str]]:
    return [(f"{p.slug}#{n}", r) for n, r in enumerate(p.rules, 1) if r.strip()]


class Library:
    """Everything a finding may cite in one review."""

    def __init__(self, project_id: int, pages: list[WikiPage], tickets: list[tuple[str, str, str]]):
        with session() as s:
            docs = {i: (t, u) for i, t, u in s.execute(select(Source.id, Source.title, Source.url).where(Source.project_id == project_id))}
        self.refs: dict[str, Ref] = {}
        for p in pages:
            url = f"{settings.public_url}/#/projects/{project_id}/wiki?page={quote(p.slug)}"
            origin = tuple(docs[i] for i in p.source_ids if i in docs)
            self.refs[p.slug] = Ref("page", p.title, url, p.body, origin)
            for rid, rule in rule_ids(p):
                self.refs[rid] = Ref("rule", p.title, url, rule, origin)
        for title, text, url in tickets:
            self.refs[title.split(" ", 1)[0].lower()] = Ref("ticket", title, url, text)

    @property
    def rules(self) -> dict[str, str]:
        return {k: r.text for k, r in self.refs.items() if r.kind == "rule"}

    def find(self, name: str) -> tuple[str, Ref] | None:
        key = re.sub(r"^(wiki|rule|page|ticket)\s*:\s*", "", name.strip().strip("[]`").lower())
        return (key, self.refs[key]) if key in self.refs else None

    def basis(self, names: list[str]) -> str:
        """The line under a finding that says what it rests on. Names that do not exist are left out."""
        out = []
        for key, r in dict(x for n in names if (x := self.find(n))).items():
            if r.kind == "page" and any(k.startswith(key + "#") for k in (self.find(n)[0] for n in names if self.find(n))):
                continue  # the rule says it better
            text = link(r.title, r.url) + (f", rule \u201c{flat(r.text, 300)}\u201d" if r.kind == "rule" else "")
            if r.origin:
                text += f" (from {', '.join(link(t, u) for t, u in r.origin[:3])}{' and more' if len(r.origin) > 3 else ''})"
            out.append(text)
        return "**Based on:** " + "; ".join(out) if out else ""


def flat(text: str, n: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= n else text[:n].rstrip() + "\u2026"


def link(title: str, url: str) -> str:
    title = re.sub(r"[\[\]]", "", flat(title, 120))
    return f"[{title}]({url.replace('(', '%28').replace(')', '%29').replace(' ', '%20')})" if url.startswith(("https://", "http://")) else title
