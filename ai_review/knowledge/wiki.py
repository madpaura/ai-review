"""The wiki the model writes and keeps up to date from raw documents.

Each new document is merged into topic pages, so knowledge adds up instead of being searched from scratch. Pages cite
their sources and carry short checkable rules, which reviews enforce. A page a person has edited is never overwritten.
"""
from __future__ import annotations

import hashlib
import re

from pydantic import BaseModel, Field
from sqlalchemy import func, select

from .. import prompts
from ..db import Source, WikiPage, now, session
from ..llm import LLM
from .graph import BM25
from .sources import Doc

CHUNK = 60_000


class Page(BaseModel):
    slug: str = Field(description="Lower-case words joined by hyphens. Reuse an existing slug to update that page.")
    title: str
    body: str = Field(description="The whole page in Markdown, including what stays from the old version. Link related pages as [[slug]].")
    rules: list[str] = Field(description="Statements a code reviewer can check, one fact each, with numbers and names. Empty if there are none.")


class Pages(BaseModel):
    pages: list[Page]


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:110] or "page"


def add_source(project_id: int, doc: Doc) -> tuple[int, bool]:
    """Store a document. Returns its id and whether it is new or changed."""
    digest = hashlib.sha256((doc.title + "\0" + doc.text).encode()).hexdigest()
    with session() as s:
        row = s.scalar(select(Source).where(Source.project_id == project_id, Source.kind == doc.kind, Source.external_id == doc.external_id))
        if row and row.digest == digest and row.status == "compiled":
            return row.id, False
        if not row:
            row = Source(project_id=project_id, kind=doc.kind, external_id=doc.external_id)
            s.add(row)
        row.title, row.text, row.url, row.digest, row.status, row.updated_at = doc.title, doc.text, doc.url, digest, "new", now()
        s.flush()
        return row.id, True


def compile_source(llm: LLM, source_id: int) -> None:
    """Merge one document into the wiki. If the model is not available this raises, and the document keeps waiting."""
    with session() as s:
        src = s.get(Source, source_id)
    if not src:
        return
    pid = src.project_id
    for start in range(0, len(src.text), CHUNK):
        part = src.text[start:start + CHUNK]
        pages = all_pages(pid)
        near = {i for i, _ in BM25({i: f"{p.title} {p.body}" for i, p in pages.items()}).search(src.title + " " + part[:8000], 5)} if pages else set()
        near |= {i for i, p in pages.items() if source_id in p.source_ids}  # what an earlier version of this document went into
        got = merge(llm, src, part, pages, near)
        shown = {pages[i].slug for i in near}
        unseen = {i for i, p in pages.items() if p.slug in {slugify(x.slug) for x in got} - shown}
        if unseen:  # it wants to replace a page it has not read: show it first, or its facts would be lost
            near |= unseen
            got = merge(llm, src, part, pages, near)
        there = {p.slug for i, p in pages.items() if i not in near}
        for page in got:
            if slugify(page.slug) not in there:
                save(pid, page, source_id)
    with session() as s:
        row = s.get(Source, source_id)
        if row and row.digest == src.digest:  # else a newer version came in meanwhile
            row.status = "compiled"


def merge(llm: LLM, src: Source, part: str, pages: dict[int, WikiPage], near: set[int]) -> list[Page]:
    listing = "\n".join(f"- {p.slug}: {p.title}{' (locked)' if p.locked else ''}" for p in pages.values()) or "(none yet)"
    close = "\n\n".join(f'<page slug="{pages[i].slug}"{" from-this-document=yes" if src.id in pages[i].source_ids else ""}>\n{pages[i].body}\nRules: {pages[i].rules}\n</page>' for i in sorted(near)) or "(none)"
    old = any(src.id in pages[i].source_ids for i in near)
    return llm.run("wiki", prompts.system(llm.cfg.prompts, "wiki"), f"Existing pages:\n{listing}\n\nClosest pages:\n{close}\n\n<document title={src.title!r} kind={src.kind!r}>\n{part}\n</document>"
                   + ("\n\nThis is a new version of a document that is already in the wiki. Replace the facts that it changes." if old else ""), Pages, effort="medium").pages


def waiting(project_id: int) -> list[int]:
    """Lengths of the documents that are not in the wiki yet."""
    with session() as s:
        return list(s.scalars(select(func.length(Source.text)).where(Source.project_id == project_id, Source.status != "compiled")))


def estimate(sizes: list[int]) -> tuple[int, int]:
    """Rough input and output tokens for reading documents of these lengths: the text, the pages sent along, and the pages written."""
    parts = sum(-(-n // CHUNK) for n in sizes)
    text = sum(sizes) // 4
    return text + parts * 6000, text // 4 + parts * 3000


def save(project_id: int, p: Page, source_id: int | None) -> bool:
    slug = slugify(p.slug)
    with session() as s:
        row = s.scalar(select(WikiPage).where(WikiPage.project_id == project_id, WikiPage.slug == slug))
        if row and row.locked:
            return False
        if not row:
            row = WikiPage(project_id=project_id, slug=slug, source_ids=[])
            s.add(row)
        row.title, row.body, row.rules, row.updated_at = p.title, p.body, p.rules, now()
        if source_id and source_id not in row.source_ids:
            row.source_ids = [*row.source_ids, source_id]
    return True


def all_pages(project_id: int) -> dict[int, WikiPage]:
    with session() as s:
        return {p.id: p for p in s.scalars(select(WikiPage).where(WikiPage.project_id == project_id).order_by(WikiPage.slug))}


def search(project_id: int, query: str, symbols: set[str] = frozenset(), limit: int = 5, near: set[str] = frozenset()) -> list[WikiPage]:
    """Pages for a query. Naming a changed symbol links a document to the code, so it counts extra.

    `near` are symbols next to the changed ones in the code graph. They count less, and only up to a point.
    """
    pages = all_pages(project_id)
    score = dict(BM25({i: f"{p.title} {p.title} {p.body} {' '.join(p.rules)}" for i, p in pages.items()}).search(query, 30)) if pages else {}
    for i, p in pages.items():
        named = set(re.findall(r"\w+", f"{p.title} {p.body} {' '.join(p.rules)}"))
        extra = 4 * len([n for n in symbols if len(n) > 3 and n in named]) + min(1.5 * len([n for n in near - symbols if len(n) > 3 and n in named]), 6)
        if extra:
            score[i] = score.get(i, 0) + extra
    return [pages[i] for i, _ in sorted(score.items(), key=lambda t: -t[1])[:limit]]
