"""Asking a server no faster than it likes: a set speed, and less when the server says so.

Data Center gives each login a bucket of requests that is refilled at intervals, and says in its headers how it stands
(https://confluence.atlassian.com/conf95/adjusting-your-code-for-rate-limiting-1573751985.html). Cloud and proxies in
front of a server only answer 429, usually with Retry-After.
"""
from __future__ import annotations

import random
import threading
import time
from collections import defaultdict
from collections.abc import Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime

import httpx

from . import jobs

LONGEST = 900  # seconds for one wait, before asking again
TRIES = 12  # refusals in a row
FORGET = 600  # seconds without a complaint after which the set speed is used again


class Busy(RuntimeError):
    pass


class Lane:
    """What all requests of this process to one server share."""

    def __init__(self):
        self.lock = threading.Lock()
        self.next = 0.0  # when the next request may go
        self.gap = 0.0  # seconds between requests that the server asks for, on top of the set speed
        self.until = 0.0  # how long that holds


_lanes: defaultdict[str, Lane] = defaultdict(Lane)


def told(r: httpx.Response, name: str) -> float:
    """A header as a number, or 0. Retry-After may also be a date."""
    v = r.headers.get(name, "")
    try:
        return max(float(v), 0)
    except ValueError:
        pass
    try:
        return max((parsedate_to_datetime(v) - datetime.now(UTC)).total_seconds(), 0)
    except (ValueError, TypeError):
        return 0


class Pace:
    def __init__(self, name: str, server: str, per_minute: int, patience: float):
        self.name, self.lane = name, _lanes[server]
        self.gap = 60 / per_minute
        self.patience = patience  # the longest wait in seconds before giving up

    def send(self, ask: Callable[[], httpx.Response]) -> httpx.Response:
        refused = 0
        while True:
            self.turn()
            r = ask()
            self.learn(r)
            if r.status_code != 429 and not (r.status_code == 503 and "retry-after" in r.headers):
                return r
            r.close()
            refused += 1
            wait = min(told(r, "retry-after") or 2 ** refused, LONGEST) * random.uniform(1, 1.2)
            with self.lane.lock:
                self.lane.next = max(self.lane.next, time.monotonic() + wait)
                if not told(r, "x-ratelimit-fillrate"):  # it does not say how fast is right
                    self.lane.gap, self.lane.until = min(max(self.gap, self.lane.gap) * 2, 30), time.monotonic() + FORGET
            if refused >= TRIES:
                raise Busy(f"{self.name} refused {TRIES} requests in a row, because it gets too many. Lower the requests per minute in the {self.name} settings.")

    def learn(self, r: httpx.Response) -> None:
        """Slow down before the bucket is empty."""
        fill, every, left, most = (told(r, f"x-ratelimit-{x}") for x in ("fillrate", "interval-seconds", "remaining", "limit"))
        if not fill or not every:
            return
        with self.lane.lock:
            if r.status_code == 429 or left < most / 4:
                self.lane.gap, self.lane.until = every / fill * 1.1, time.monotonic() + FORGET
            if r.status_code < 400 and (rest := told(r, "retry-after")):
                self.lane.next = max(self.lane.next, time.monotonic() + min(rest, LONGEST))

    def turn(self) -> None:
        """Wait until the next request may go. Says so in the job's log if it takes a while, and lets the job be stopped."""
        with self.lane.lock:
            t = time.monotonic()
            gap = max(self.gap, self.lane.gap if t < self.lane.until else 0)
            start = max(t, self.lane.next)
            wait = start - t
            if wait > self.patience:
                raise Busy(f"{self.name} takes no more requests from this login for now. Try again in {round(wait) + 1} seconds.")
            self.lane.next = start + gap
        if wait >= 5:
            text = f"{self.name} limits the number of requests. Waiting {round(wait)} seconds"
            jobs.note(text + ".")
            jobs.progress(text)
        while (left := start - time.monotonic()) > 0:
            if wait >= 1:
                jobs.checkpoint()
            time.sleep(min(left, 1))
        if wait >= 5:
            jobs.progress(f"Reading {self.name}")
