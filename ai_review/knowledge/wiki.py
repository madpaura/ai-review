"""The wiki the model writes and keeps up to date from raw documents.

Each new document is merged into topic pages, so knowledge adds up instead of being searched from scratch. Pages cite
their sources and carry short checkable rules, which reviews enforce. A page a person has edited is never overwritten.
"""
from __future__ import annotations

import hashlib
import re
from datetime import datetime

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select, update

from .. import jobs, prompts
from ..db import Pick, Picture, Project, Source, WikiPage, now, session
from ..llm import LLM
from .graph import BM25
from .sources import Doc, included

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


def alone(s, project_id: int) -> None:
    """Hold the project while documents and pages change together, so that a removal and a running build do not mix."""
    s.execute(update(Project).where(Project.id == project_id).values(enabled=Project.enabled))  # locks the row, and SQLite as a whole


def modes(s, project_id: int, kind: str) -> dict[str, str]:
    return dict(s.execute(select(Pick.node, Pick.mode).where(Pick.project_id == project_id, Pick.kind == kind)).all())


def add_source(project_id: int, doc: Doc) -> tuple[int, bool]:
    """Store a document. Returns its id and whether it is new or changed. The id is 0 if the pick for it was removed meanwhile."""
    digest = hashlib.sha256((doc.title + "\0" + doc.text).encode()).hexdigest()
    with session() as s:
        alone(s, project_id)
        if doc.kind in ("confluence", "jira") and not included(modes(s, project_id, doc.kind), doc.external_id, doc.trail):
            return 0, False
        row = s.scalar(select(Source).where(Source.project_id == project_id, Source.kind == doc.kind, Source.external_id == doc.external_id))
        if row:
            row.trail, row.read_at = doc.trail, now()
        if row and row.digest == digest and row.status == "compiled":
            return row.id, False
        if not row:
            row = Source(project_id=project_id, kind=doc.kind, external_id=doc.external_id, trail=doc.trail, read_at=now())
            s.add(row)
        row.pictures, row.note, row.unread = doc.pictures, doc.note, ""
        row.title, row.text, row.url, row.digest, row.status, row.updated_at = doc.title, doc.text, doc.url, digest, "new", now()
        s.flush()
        return row.id, True


def read_since(project_id: int, kind: str, since: datetime) -> set[str]:
    with session() as s:
        return set(s.scalars(select(Source.external_id).where(Source.project_id == project_id, Source.kind == kind, Source.read_at >= since)))


def set_trails(project_id: int, kind: str, trails: dict[str, list[str]]) -> None:
    """Once all is read it is known where each document lies, also if several picks lead to it."""
    with session() as s:
        alone(s, project_id)
        for row in s.scalars(select(Source).where(Source.project_id == project_id, Source.kind == kind)):
            if row.external_id in trails and row.trail != trails[row.external_id]:
                row.trail = trails[row.external_id]


def pick(project_id: int, kind: str, node: str, title: str, trail: list[str], mode: str) -> None:
    """Choose a node with all that lies below it ("tree"), or alone ("one")."""
    with session() as s:
        alone(s, project_id)
        rows = {p.node: p for p in s.scalars(select(Pick).where(Pick.project_id == project_id, Pick.kind == kind))}
        if mode == "tree":
            for p in rows.values():  # what was decided below it no longer counts
                if p.node == node or node in p.trail:
                    s.delete(p)
        elif node in rows and rows[node].mode == "tree":
            return
        elif node in rows:
            s.delete(rows[node])
        s.flush()
        if not included(modes(s, project_id, kind), node, trail):
            s.add(Pick(project_id=project_id, kind=kind, node=node, title=title, trail=trail, mode=mode))


def clear(project_id: int, kind: str, items: list[tuple[str, str, list[str]]], dry: bool = False) -> dict:
    """Take nodes and all below them out of the wiki, with what the wiki holds from there. Each is (node, title, trail). None means all of Confluence or Jira.

    With `dry` nothing changes, and the answer says what would.
    """
    with session() as s:
        alone(s, project_id)
        docs = s.scalars(select(Source).where(Source.project_id == project_id, Source.kind == kind)).all()
        ids: set[int] = set()
        for node, title, trail in items or [("", "", [])]:
            picks = s.scalars(select(Pick).where(Pick.project_id == project_id, Pick.kind == kind)).all()
            under = [d for d in docs if not node or d.external_id == node or node in d.trail]
            gone = [p for p in picks if not node or p.node == node or node in p.trail]
            left = {p.node: p.mode for p in picks if p not in gone}
            query = node.startswith("query:")
            if query:  # what another pick also names stays
                under = [d for d in under if not included(left, d.external_id, d.trail)]
            for p in gone:
                s.delete(p)
            s.flush()
            # Something above it is picked, or a query finds it too: note that it stays out, or the next read brings it back.
            if node and not query and (included(left, node, trail) or any(included(left, d.external_id, d.trail) for d in under)):
                s.add(Pick(project_id=project_id, kind=kind, node=node, title=title, trail=trail, mode="none"))
                s.flush()
            ids |= {d.id for d in under}
        done = forget(s, project_id, ids)
        if dry:
            s.rollback()
    return done


def forget(s, project_id: int, ids: set[int]) -> dict:
    """Remove documents and what the wiki says because of them. A page that also rests on other documents is written again from those."""
    docs = {d.id: d for d in s.scalars(select(Source).where(Source.project_id == project_id))}
    ids &= set(docs)
    done = {"documents": len(ids), "deleted": 0, "rewritten": 0, "kept": 0}
    for p in s.scalars(select(WikiPage).where(WikiPage.project_id == project_id)).all():
        if not ids & set(p.source_ids):
            continue
        rest = [i for i in p.source_ids if i in docs and i not in ids]
        done["kept" if p.locked else "rewritten" if rest else "deleted"] += 1
        if p.locked:
            p.source_ids = rest
            continue
        for i in rest:
            docs[i].status = "new"
        s.delete(p)
    used = {(d.kind, x["id"]) for d in docs.values() if d.id not in ids for x in d.pictures}
    for d in (docs[i] for i in ids):
        for x in d.pictures:
            if (d.kind, x["id"]) not in used:
                s.execute(delete(Picture).where(Picture.project_id == project_id, Picture.kind == d.kind, Picture.ref == x["id"]))
        s.delete(d)
    return done


def clear_all(project_id: int) -> None:
    with session() as s:
        alone(s, project_id)
        for t in (Pick, Picture, WikiPage, Source):
            s.execute(delete(t).where(t.project_id == project_id))


def compile_source(llm: LLM, source_id: int, reader=None) -> None:
    """Merge one document into the wiki. If the model is not available this raises, and the document keeps waiting."""
    with session() as s:
        src = s.get(Source, source_id)
    if not src:
        return
    pid, text, unread = src.project_id, src.text, ""
    if reader and src.pictures:
        text, unread = reader.fill(src)
    start = tries = 0
    wrote: list[str] = []
    while start < len(text):
        part = text[start:start + CHUNK]
        pages = all_pages(pid)
        near = {i for i, _ in BM25({i: f"{p.title} {p.body}" for i, p in pages.items()}).search(src.title + " " + part[:8000], 5)} if pages else set()
        near |= {i for i, p in pages.items() if source_id in p.source_ids}  # what an earlier version of this document went into
        jobs.checkpoint()
        jobs.progress(f"Writing pages from {src.title}" + (f", part {start // CHUNK + 1} of {-(-len(text) // CHUNK)}" if len(text) > CHUNK else ""))
        got = merge(llm, src, part, pages, near)
        shown = {pages[i].slug for i in near}
        unseen = {i for i, p in pages.items() if p.slug in {slugify(x.slug) for x in got} - shown}
        if unseen:  # it wants to replace a page it has not read: show it first, or its facts would be lost
            near |= unseen
            got = merge(llm, src, part, pages, near)
        there = {p.slug for i, p in pages.items() if i not in near}
        with session() as s:
            alone(s, pid)
            row = s.get(Source, source_id)
            if not row or row.digest != src.digest:
                return  # removed, or a newer version came in meanwhile
            at = dict(s.execute(select(WikiPage.id, WikiPage.updated_at).where(WikiPage.id.in_(near))).all())
            if any(at.get(i) != pages[i].updated_at for i in near) and tries < 3:
                tries += 1  # a page it read was removed or edited meanwhile, so its answer may bring back what is gone
                continue
            for page in got:
                if slugify(page.slug) not in there and put(s, pid, page, source_id):
                    wrote.append(page.title)
        start, tries = start + CHUNK, 0
    with session() as s:
        row = s.get(Source, source_id)
        if row and row.digest == src.digest:
            row.status, row.unread = "compiled", unread
    jobs.note(f"{src.title}: " + (f"wrote {', '.join(dict.fromkeys(wrote))}." if wrote else "nothing for the wiki in it."))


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
    with session() as s:
        return put(s, project_id, p, source_id)


def put(s, project_id: int, p: Page, source_id: int | None) -> bool:
    slug = slugify(p.slug)
    row = s.scalar(select(WikiPage).where(WikiPage.project_id == project_id, WikiPage.slug == slug))
    if row and row.locked:
        return False
    if not row:
        row = WikiPage(project_id=project_id, slug=slug, source_ids=[])
        s.add(row)
    row.title, row.body, row.rules, row.updated_at = p.title, p.body, p.rules, now()
    if source_id and source_id not in row.source_ids:
        row.source_ids = [*row.source_ids, source_id]
    s.flush()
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
