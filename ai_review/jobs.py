"""A small queue in the database. Jobs with the same key never run at the same time, and a waiting one is replaced."""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime, timedelta

from sqlalchemy import exists, select, update
from sqlalchemy.orm import aliased

from .db import Job, now, session

log = logging.getLogger(__name__)
STALE = timedelta(minutes=5)
MAX_ATTEMPTS = 3


def enqueue(project_id: int, kind: str, key: str = "", payload: dict | None = None) -> int:
    key = f"{project_id}:{kind}:{key}" if key else ""
    with session() as s:
        if key:
            waiting = s.scalar(select(Job).where(Job.key == key, Job.status == "queued"))
            if waiting:
                old = waiting.payload
                waiting.payload = {**(payload or {}), **({"forced": True} if old.get("forced") else {})}
                return waiting.id
        j = Job(project_id=project_id, kind=kind, key=key, payload=payload or {})
        s.add(j)
        s.flush()
        return j.id


def last(project_id: int, *kinds: str, status: str = "") -> Job | None:
    with session() as s:
        q = select(Job).where(Job.project_id == project_id, Job.kind.in_(kinds)).order_by(Job.id.desc()).limit(1)
        return s.scalar(q.where(Job.status == status) if status else q)


EVERY = {"weekly": timedelta(days=7), "monthly": timedelta(days=30)}


def next_wiki_update(project_id: int, every: str) -> datetime | None:
    """When the schedule updates the wiki next. None if it is off, not built yet, or at work."""
    job = last(project_id, "wiki")
    if every not in EVERY or not job or job.status in ("queued", "running") or not last(project_id, "wiki", status="done"):
        return None
    return job.created_at + EVERY[every]


def claim() -> Job | None:
    other = aliased(Job)
    with session() as s:
        s.execute(update(Job).where(Job.status == "running", Job.claimed_at < now() - STALE).values(status="queued"))  # its worker died
        for jid in s.scalars(select(Job.id).where(Job.status == "queued", Job.run_after <= now()).order_by(Job.id).limit(20)).all():
            busy = exists().where(other.key == Job.key, other.key != "", other.status == "running", other.id != Job.id)
            won = s.execute(update(Job).where(Job.id == jid, Job.status == "queued", ~busy).values(status="running", claimed_at=now(), attempts=Job.attempts + 1)
                            .execution_options(synchronize_session=False))
            if won.rowcount:
                s.commit()
                return s.get(Job, jid, populate_existing=True)
    return None


def run_one(handlers: dict) -> bool:
    job = claim()
    if not job:
        return False
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(60):
            with session() as s:
                s.execute(update(Job).where(Job.id == job.id).values(claimed_at=now()))
    threading.Thread(target=beat, daemon=True).start()
    status, error, later = "done", "", now()
    try:
        handlers[job.kind](job.project_id, **job.payload)
    except Exception as e:
        log.exception("job %s (%s) failed", job.id, job.kind)
        error = f"{type(e).__name__}: {e}"[:2000]
        # Answering a comment twice is worse than not answering, so chat is not repeated.
        status = "queued" if job.attempts < MAX_ATTEMPTS and job.kind != "chat" else "failed"
        later = now() + timedelta(seconds=30 * 4 ** job.attempts)
    finally:
        stop.set()
    with session() as s:
        s.execute(update(Job).where(Job.id == job.id).values(status=status, error=error, run_after=later))
    return True


def loop(handlers: dict, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            if not run_one(handlers):
                stop.wait(1)
        except Exception:
            log.exception("queue error")
            time.sleep(5)
