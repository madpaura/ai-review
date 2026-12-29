from __future__ import annotations

import logging
import threading

from sqlalchemy import select

from . import chat, gitops, jobs, learn, pipeline
from .config import settings
from .db import Project, PullRequest, Source, now, session
from .knowledge import wiki
from .knowledge.sources import Atlassian
from .llm import LLM, LLMUnavailable
from .schema import ProjectSettings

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


def do_sync(project_id: int) -> None:
    """Read Confluence and Jira. Changed documents then wait for the next wiki build or update. No model is used."""
    _, cfg, secrets, _ = pipeline.open_project(project_id)
    a = Atlassian(cfg.knowledge, secrets)
    fresh = [wiki.add_source(project_id, d)[1] for d in [*a.confluence(), *a.jira()]]
    log.info("project %s: %s documents, %s new or changed", project_id, len(fresh), sum(fresh))


def do_wiki(project_id: int, sync: bool = False) -> None:
    """Build the wiki, or bring it up to date: only documents that are new or changed are read, one after another,
    since each builds on the pages before it."""
    if sync:
        do_sync(project_id)
    _, cfg, _, _ = pipeline.open_project(project_id)
    llm = LLM(project_id, cfg)
    with session() as s:
        todo = list(s.scalars(select(Source.id).where(Source.project_id == project_id, Source.status != "compiled").order_by(Source.id)))
    for sid in todo:
        try:
            wiki.compile_source(llm, sid)
        except LLMUnavailable:
            raise  # no key, no budget: the rest keeps waiting, and the page shows why
        except Exception:
            log.exception("source %s failed", sid)
            with session() as s:
                if row := s.get(Source, sid):
                    row.status = "failed"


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
        due = jobs.next_wiki_update(p.id, ProjectSettings.model_validate(p.settings).knowledge.update)
        if due and due <= now():
            jobs.enqueue(p.id, "wiki", "wiki", {"sync": True})


def schedule_loop(stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            schedule()
            sweep()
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
