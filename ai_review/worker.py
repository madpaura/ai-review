from __future__ import annotations

import logging
import threading

from sqlalchemy import select

from . import chat, gitops, jobs, learn, pipeline, scope
from .config import settings
from .db import Pick, Project, PullRequest, Source, now, session
from .knowledge import pictures, sources, wiki
from .knowledge.sources import Atlassian
from .llm import LLM, LLMUnavailable

log = logging.getLogger(__name__)


def do_review(project_id: int, number: int, forced: bool = False, trial: dict | None = None) -> None:
    pipeline.review_pr(project_id, number, forced, trial)


def do_likes(project_id: int, number: int) -> None:
    _, cfg, _, host = pipeline.open_project(project_id)
    with session() as s:
        pr_id = s.scalar(select(PullRequest.id).where(PullRequest.project_id == project_id, PullRequest.number == number))
    if pr_id:
        learn.collect(project_id, cfg, host, pr_id, number)


def do_index(project_id: int) -> None:
    log.info("indexed project %s: %s", project_id, pipeline.index_project(project_id))


def do_sync(project_id: int, kind: str) -> None:
    """Read what was picked in Confluence or in Jira. Changed documents then wait for the next wiki build or update. No model is used."""
    _, cfg, secrets, _ = pipeline.open_project(project_id)
    a = Atlassian(cfg.knowledge, secrets)
    with session() as s:
        picks = s.scalars(select(Pick).where(Pick.project_id == project_id, Pick.kind == kind).order_by(Pick.id)).all()
    if not a.site(kind).url or not picks:
        return jobs.note(f"Nothing is picked in {kind.capitalize()}.")
    jobs.progress(f"Opening {kind.capitalize()}", 0, 0)
    docs, notes, cut = sources.read(a, kind, picks, cfg.knowledge.max_documents)
    fresh = [wiki.add_source(project_id, d)[1] for d in docs.values()]
    jobs.note(f"{kind.capitalize()}: {len(fresh)} documents, {sum(fresh)} new or changed.")
    if cut:
        jobs.note(f"There is more than the limit of {cfg.knowledge.max_documents} documents, so the rest was not read.", "warning")
        last = next(p for p in reversed(picks) if p.mode != "none")
        notes[last.node] = f"Only the first {cfg.knowledge.max_documents} documents were read. Pick less, or raise the limit under Settings, Wiki updates."
    with session() as s:
        for p in s.scalars(select(Pick).where(Pick.id.in_([p.id for p in picks]))):
            p.note = notes.get(p.node, "")
    log.info("project %s: %s documents from %s, %s new or changed", project_id, len(fresh), kind, sum(fresh))


def do_wiki(project_id: int, sync: bool = False) -> None:
    """Build the wiki, or bring it up to date: only documents that are new or changed are read, one after another,
    since each builds on the pages before it."""
    failed, done = [], jobs.before()  # a paused build goes on from here
    for kind in ("confluence", "jira") if sync else ():
        try:
            do_sync(project_id, kind)
        except Exception as e:  # one being away does not hold up the other, or the documents that are here
            log.exception("reading %s failed", kind)
            failed.append(str(e))
            jobs.note(f"{kind.capitalize()} could not be read: {e}", "error")
    _, cfg, secrets, _ = pipeline.open_project(project_id)
    llm, reader = LLM(project_id, cfg), pictures.Reader(project_id, cfg, secrets)
    with session() as s:
        todo = list(s.scalars(select(Source.id).where(Source.project_id == project_id, Source.status != "compiled").order_by(Source.id)))
    total = done + len(todo)
    bad = 0
    jobs.note(f"{len(todo)} documents to take in.")
    for n, sid in enumerate(todo):
        jobs.progress(None, done + n, total)
        jobs.checkpoint()
        try:
            wiki.compile_source(llm, sid, reader)
        except LLMUnavailable:
            raise  # no key, no budget: the rest keeps waiting, and the page shows why
        except Exception as e:
            log.exception("source %s failed", sid)
            bad += 1
            with session() as s:
                row = s.get(Source, sid)
                if row:
                    row.status = "failed"
            jobs.note(f"{row.title if row else 'A removed document'} failed: {type(e).__name__}: {e}", "error")
    jobs.progress("", total, total)
    if bad:
        jobs.note(f"{bad} of {len(todo)} documents failed. They are tried again at the next update.", "warning")
    if failed:
        raise RuntimeError(" ".join(failed))


HANDLERS = {"review": do_review, "chat": lambda project_id, event: chat.handle(project_id, event), "index": do_index, "likes": do_likes, "sync": do_sync, "wiki": do_wiki}


def sweep() -> None:
    """Remove the local copies of repositories whose project was deleted."""
    there = gitops.mirrors()  # listed first, so one made for a new project meanwhile is not touched
    with session() as s:
        keep = set(s.scalars(select(Project.id)))
    for pid, path in there.items():
        if pid not in keep:
            gitops.remove(path)


def schedule() -> None:
    """Queue the wiki updates that are due. The first build is never automatic, since a person should see its cost first."""
    with session() as s:
        projects = s.scalars(select(Project).where(Project.enabled)).all()
    for p in projects:
        due = jobs.next_wiki_update(p.id, scope.of(p).knowledge.update)
        if due and due <= now():
            jobs.enqueue(p.id, "wiki", "wiki", {"sync": True})


def schedule_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            schedule()
            sweep()
            jobs.tidy()
        except Exception:
            log.exception("the schedule failed")
        stop.wait(600)


def main() -> None:
    stop = threading.Event()
    threads = [threading.Thread(target=jobs.loop, args=(HANDLERS, stop), daemon=True) for _ in range(settings.worker_threads)]
    threads.append(threading.Thread(target=schedule_loop, args=(stop,), daemon=True))
    for t in threads:
        t.start()
    log.info("worker ready with %s threads", settings.worker_threads)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        stop.set()
