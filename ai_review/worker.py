from __future__ import annotations

import logging
import threading

from sqlalchemy import select

from . import chat, jobs, pipeline
from .config import settings
from .db import Source, session
from .knowledge import wiki
from .knowledge.sources import Atlassian
from .llm import LLM

log = logging.getLogger(__name__)


def do_review(project_id: int, number: int, forced: bool = False, trial: dict | None = None) -> None:
    pipeline.review_pr(project_id, number, forced, trial)


def do_index(project_id: int) -> None:
    log.info("indexed project %s: %s", project_id, pipeline.index_project(project_id))
    _, cfg, _, _ = pipeline.open_project(project_id)
    wiki.write_code_map(LLM(project_id, cfg), project_id)


def do_ingest(project_id: int) -> None:
    """Compile every waiting document, one after another, since each builds on the pages before it."""
    _, cfg, _, _ = pipeline.open_project(project_id)
    llm = LLM(project_id, cfg)
    while True:
        with session() as s:
            sid = s.scalar(select(Source.id).where(Source.project_id == project_id, Source.status == "new").order_by(Source.id))
        if not sid:
            return
        try:
            wiki.compile_source(llm, sid)
        except Exception:
            log.exception("source %s failed", sid)
            with session() as s:
                s.get(Source, sid).status = "failed"


def do_sync(project_id: int) -> None:
    _, cfg, secrets, _ = pipeline.open_project(project_id)
    a = Atlassian(cfg.knowledge, secrets)
    fresh = [wiki.add_source(project_id, d)[1] for d in [*a.confluence(), *a.jira()]]
    log.info("project %s: %s documents, %s new or changed", project_id, len(fresh), sum(fresh))
    if any(fresh):
        do_ingest(project_id)


HANDLERS = {"review": do_review, "chat": lambda project_id, event: chat.handle(project_id, event), "index": do_index, "ingest": do_ingest, "sync": do_sync}


def main() -> None:
    stop = threading.Event()
    threads = [threading.Thread(target=jobs.loop, args=(HANDLERS, stop), daemon=True) for _ in range(settings.worker_threads)]
    for t in threads:
        t.start()
    log.info("worker ready with %s threads", len(threads))
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        stop.set()
