"""The wiki the model writes and keeps up to date from raw documents.

Each new document is merged into topic pages, so knowledge adds up instead of being searched from scratch. Pages cite
their sources and carry short checkable rules, which reviews enforce. A page a person has edited is never overwritten.
"""
from __future__ import annotations

import hashlib
import re

from pydantic import BaseModel, Field
from sqlalchemy import select

from .. import prompts
from ..db import Source, WikiPage, now, session
from ..llm import LLM, LLMUnavailable
from .graph import BM25, Graph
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


def compile_source(llm: LLM, source_id: int) -> int:
    """Merge one document into the wiki. Without a model, the document becomes a page as it is."""
    with session() as s:
        src = s.get(Source, source_id)
        if not src:
            return 0
        pid = src.project_id
    written = 0
    try:
        for start in range(0, len(src.text), CHUNK):
            part = src.text[start:start + CHUNK]
            pages = all_pages(pid)
            near = [pages[i] for i, _ in BM25({i: f"{p.title} {p.body}" for i, p in pages.items()}).search(src.title + " " + part[:8000], 5)] if pages else []
            listing = "\n".join(f"- {p.slug}: {p.title}{' (locked)' if p.locked else ''}" for p in pages.values()) or "(none yet)"
            close = "\n\n".join(f'<page slug="{p.slug}">\n{p.body}\nRules: {p.rules}\n</page>' for p in near) or "(none)"
            got = llm.run("wiki", prompts.system(llm.cfg.prompts, "wiki"), f"Existing pages:\n{listing}\n\nClosest pages:\n{close}\n\n<document title={src.title!r} kind={src.kind!r}>\n{part}\n</document>",
                          Pages, effort="medium")
            written += sum(save(pid, p, source_id) for p in got.pages)
    except LLMUnavailable:
        written += save(pid, Page(slug=slugify(f"{src.kind}-{src.title}"), title=src.title, body=src.text, rules=[]), source_id)
    with session() as s:
        s.get(Source, source_id).status = "compiled"
    return written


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
        if p.slug == "code-map":
            continue  # it names every main symbol, which says nothing about this change
        named = set(re.findall(r"\w+", f"{p.title} {p.body} {' '.join(p.rules)}"))
        extra = 4 * len([n for n in symbols if len(n) > 3 and n in named]) + min(1.5 * len([n for n in near - symbols if len(n) > 3 and n in named]), 6)
        if extra:
            score[i] = score.get(i, 0) + extra
    return [pages[i] for i, _ in sorted(score.items(), key=lambda t: -t[1])[:limit]]


class CodeMap(BaseModel):
    body: str = Field(description="Markdown. One short section per group: what it does and how it relates to the others.")


def write_code_map(llm: LLM, project_id: int) -> None:
    """One page that describes the clusters found in the code graph."""
    groups = Graph(project_id).groups()
    if not groups:
        return
    facts = "\n".join(f"Group {g['id'] + 1} ({g['size']} items)\n  files: {', '.join(g['files'])}\n  main symbols: {', '.join(g['symbols'])}" for g in groups)
    try:
        body = llm.run("wiki", "You describe the structure of a codebase for reviewers. Use only the facts given; say when a purpose is a guess from names.",
                       f"Clusters of the code graph:\n{facts}", CodeMap, effort="medium").body
    except LLMUnavailable:
        body = "\n\n".join(f"## Group {g['id'] + 1}\n\nFiles: {', '.join(f'`{f}`' for f in g['files'])}\n\nMain symbols: {', '.join(f'`{n}`' for n in g['symbols'])}" for g in groups)
    save(project_id, Page(slug="code-map", title="Code map", body=body, rules=[]), None)
