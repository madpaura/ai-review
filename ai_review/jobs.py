"""A small queue in the database. Jobs with the same key never run at the same time, and a waiting one is replaced.

A running job says how far it is with `progress`, writes its log with `note`, and stops at the next `checkpoint` if someone
cancelled or paused it. Outside a job these do nothing, so the code that calls them also works on its own.
"""
from __future__ import annotations

import logging
import threading
import time
from contextvars import ContextVar
from datetime import datetime, timedelta

from sqlalchemy import delete, exists, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased

from .db import Job, JobLog, Run, now, session

log = logging.getLogger(__name__)
STALE = timedelta(minutes=5)
MAX_ATTEMPTS = 3
MAX_LINES = 5000
KEEP_LOGS = timedelta(days=30)
ACTIVE = ("queued", "running", "paused")
_job: ContextVar[int] = ContextVar("job", default=0)


class Stopped(BaseException):
    """Someone cancelled or paused the job. Not an Exception, so that no handler for failures takes it for one."""

    def __init__(self, how: str):
        super().__init__(how)
        self.how = how  # cancel | pause


# ---- for the code that does the work. Do not call these while a session with changes is open. --------

def current() -> int:
    return _job.get()


def note(text: str, level: str = "info") -> None:
    """A line in the job's log: info, warning or error."""
    if not (jid := _job.get()):
        return
    try:
        with session() as s:
            n = s.scalar(select(func.count(JobLog.id)).where(JobLog.job_id == jid))
            if n < MAX_LINES:
                s.add(JobLog(job_id=jid, level=level, text=text[:2000] if n < MAX_LINES - 1 else "The log is full. The job goes on."))
    except IntegrityError:
        raise Stopped("cancel") from None  # its project was deleted


def progress(step: str | None = None, done: int | None = None, total: int | None = None) -> None:
    """What it does now, and how much of how much is done. A total of 0 means that it is not known."""
    values = {k: v for k, v in (("step", step and step[:300]), ("done", done), ("total", total)) if v is not None}
    if (jid := _job.get()) and values:
        with session() as s:
            s.execute(update(Job).where(Job.id == jid).values(**values))


def checkpoint() -> None:
    if not (jid := _job.get()):
        return
    with session() as s:
        wish = s.scalar(select(Job.wish).where(Job.id == jid))
    if wish or wish is None:  # None: its project was deleted
        raise Stopped(wish or "cancel")


def before() -> int:
    """How much was done before the job was paused or tried again. Work of unknown length does not count: it starts over."""
    with session() as s:
        return s.scalar(select(Job.done).where(Job.id == _job.get(), Job.total > 0)) or 0


def since() -> datetime:
    """When the job started, also if it was paused or tried again after that. Now, outside a job."""
    with session() as s:
        return s.scalar(select(Job.started_at).where(Job.id == _job.get())) or now()


# ---- the queue -------------------------------------------------------------------------------

def enqueue(project_id: int, kind: str, key: str = "", payload: dict | None = None) -> int:
    key = f"{project_id}:{kind}:{key}" if key else ""
    with session() as s:
        if key:
            waiting = s.scalar(select(Job).where(Job.key == key, Job.status.in_(("queued", "paused"))).order_by(Job.id.desc()).limit(1))
            if waiting:
                old = waiting.payload
                waiting.payload = {**(payload or {}), **({"forced": True} if old.get("forced") else {})}
                if waiting.status == "paused" or waiting.error:  # asked for again, so it does not wait for its next try
                    waiting.status, waiting.wish, waiting.run_after = "queued", "", now()
                return waiting.id
        j = Job(project_id=project_id, kind=kind, key=key, payload=payload or {})
        s.add(j)
        s.flush()
        return j.id


def cancel(job_id: int) -> bool:
    """A waiting job is cancelled at once, a running one at its next checkpoint."""
    return _stop(job_id, "cancel", {"status": "cancelled", "finished_at": now()}, ("queued", "paused"))


def pause(job_id: int) -> bool:
    return _stop(job_id, "pause", {"status": "paused"}, ("queued",))


def _stop(job_id: int, wish: str, values: dict, waiting: tuple[str, ...]) -> bool:
    with session() as s:
        if s.execute(update(Job).where(Job.id == job_id, Job.status.in_(waiting)).values(**values, wish="", step="")).rowcount:
            s.add(JobLog(job_id=job_id, text="Cancelled." if wish == "cancel" else "Paused."))
            return True
        return bool(s.execute(update(Job).where(Job.id == job_id, Job.status == "running").values(wish=wish)).rowcount)


def resume(job_id: int) -> bool:
    with session() as s:
        if s.execute(update(Job).where(Job.id == job_id, Job.status == "paused").values(status="queued", wish="", run_after=now())).rowcount:
            return True
        return bool(s.execute(update(Job).where(Job.id == job_id, Job.status == "running", Job.wish == "pause").values(wish="")).rowcount)


def now_please(job_id: int) -> bool:
    """Run a job that waits for its next try at once."""
    with session() as s:
        return bool(s.execute(update(Job).where(Job.id == job_id, Job.status == "queued").values(run_after=now())).rowcount)


def last(project_id: int, *kinds: str, status: str = "") -> Job | None:
    with session() as s:
        q = select(Job).where(Job.project_id == project_id, Job.kind.in_(kinds)).order_by(Job.id.desc()).limit(1)
        return s.scalar(q.where(Job.status == status) if status else q)


def last_read(project_id: int, kind: str) -> Job | None:
    """The latest read of Confluence or of Jira."""
    with session() as s:
        return s.scalar(select(Job).where(Job.project_id == project_id, Job.key == f"{project_id}:sync:{kind}").order_by(Job.id.desc()).limit(1))


EVERY = {"weekly": timedelta(days=7), "monthly": timedelta(days=30)}


def next_wiki_update(project_id: int, every: str) -> datetime | None:
    """When the schedule updates the wiki next. None if it is off, not built yet, paused, or at work."""
    job = last(project_id, "wiki")
    if every not in EVERY or not job or job.status in ACTIVE or not last(project_id, "wiki", status="done"):
        return None
    return job.created_at + EVERY[every]


def claim() -> Job | None:
    other = aliased(Job)
    with session() as s:
        s.execute(update(Job).where(Job.status == "running", Job.claimed_at < now() - STALE).values(status="queued"))  # its worker died
        for jid in s.scalars(select(Job.id).where(Job.status == "queued", Job.run_after <= now()).order_by(Job.id).limit(20)).all():
            busy = exists().where(other.key == Job.key, other.key != "", other.status == "running", other.id != Job.id)
            won = s.execute(update(Job).where(Job.id == jid, Job.status == "queued", ~busy).values(status="running", claimed_at=now(), attempts=Job.attempts + 1, started_at=func.coalesce(Job.started_at, now()))
                            .execution_options(synchronize_session=False))
            if won.rowcount:
                s.commit()
                return s.get(Job, jid, populate_existing=True)
    return None


def _beat(job_id: int) -> None:
    with session() as s:
        s.execute(update(Job).where(Job.id == job_id).values(claimed_at=now()))


def run_one(handlers: dict) -> bool:
    job = claim()
    if not job:
        return False
    stop = threading.Event()

    def beat() -> None:
        while not stop.wait(60):
            _try(_beat, job.id)  # a busy database must not end this thread, or another worker takes the job
    threading.Thread(target=beat, daemon=True).start()
    status, error, later, attempts = "done", "", now(), job.attempts
    mine = _job.set(job.id)
    t0 = time.monotonic()
    try:
        with session() as s:  # a worker that died in the middle left its review open
            s.execute(update(Run).where(Run.job_id == job.id, Run.status == "running").values(status="failed", error="The worker stopped in the middle of this review.", finished_at=now()))
        checkpoint()
        note("Started." if job.attempts == 1 else f"Started again, attempt {job.attempts}.")
        handlers[job.kind](job.project_id, **job.payload)
        note(f"Done in {spent(t0)}.")
    except Stopped as e:
        status, attempts = ("paused", 0) if e.how == "pause" else ("cancelled", attempts)
        _try(note, "Paused. Nothing that is done is lost." if e.how == "pause" else "Cancelled.")
    except Exception as e:
        log.exception("job %s (%s) failed", job.id, job.kind)
        error = f"{type(e).__name__}: {e}"[:2000]
        # Answering a comment twice is worse than not answering, so chat is not repeated.
        status = "queued" if job.attempts < MAX_ATTEMPTS and job.kind != "chat" else "failed"
        later = now() + timedelta(seconds=30 * 4 ** job.attempts)
        _try(note, error + (f" It is tried again in {30 * 4 ** job.attempts // 60} minutes." if status == "queued" else ""), "error")
    finally:
        _job.reset(mine)
        stop.set()
    ended = {} if status in ("queued", "paused") else {"finished_at": now()}
    with session() as s:
        s.execute(update(Job).where(Job.id == job.id).values(status=status, error=error, run_after=later, attempts=attempts, wish="", step="", **ended))
    return True


def _try(fn, *a) -> None:
    try:
        fn(*a)
    except (Exception, Stopped):  # the project, and the job with it, may be gone
        log.exception("could not write to the job's log")


def spent(t0: float) -> str:
    n = round(time.monotonic() - t0)
    return f"{n} s" if n < 90 else f"{n // 60} min {n % 60} s"


def tidy() -> None:
    """Drop old logs. The jobs themselves stay, since the schedule looks at them."""
    with session() as s:
        s.execute(delete(JobLog).where(JobLog.at < now() - KEEP_LOGS))


def loop(handlers: dict, stop: threading.Event) -> None:
    while not stop.is_set():
        try:
            if not run_one(handlers):
                stop.wait(1)
        except Exception:
            log.exception("queue error")
            time.sleep(5)
