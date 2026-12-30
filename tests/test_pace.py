"""Not asking a server faster than it likes, and going on after a stop."""
import types

import httpx
import pytest
from test_wiki_picks import drain, view, w  # noqa: F401

from ai_review import jobs, pace, worker
from ai_review.db import Job, session


@pytest.fixture
def clock(monkeypatch):
    t = types.SimpleNamespace(now=1000.0)
    monkeypatch.setattr(pace, "time", types.SimpleNamespace(monotonic=lambda: t.now, sleep=lambda s: setattr(t, "now", t.now + s)))
    monkeypatch.setattr(pace.random, "uniform", lambda a, b: a)
    pace._lanes.clear()
    yield t
    pace._lanes.clear()


OK = httpx.Response(200)


def sent(clock, p, answers):
    """The seconds at which each request left."""
    at, answers = [], iter(answers)

    def ask():
        at.append(round(clock.now - 1000, 1))
        return next(answers)
    while len(at) < 100:
        try:
            p.send(ask)
        except (StopIteration, RuntimeError):
            break
    return at


def test_requests_keep_to_the_set_speed(clock):
    assert sent(clock, pace.Pace("Confluence", "a", 60, 20), [OK] * 4)[:4] == [0, 1, 2, 3]


def test_it_waits_as_long_as_the_server_says(clock):
    no = httpx.Response(429, headers={"Retry-After": "40"})
    at = sent(clock, pace.Pace("Confluence", "a", 600, 1800), [OK, no, OK, OK])
    assert at[1] == 0.1 and at[2] == pytest.approx(40.1, abs=0.2)
    assert at[3] - at[2] >= 0.2 - 0.01  # and is slower from then on


def test_it_doubles_the_wait_if_the_server_does_not_say(clock):
    at = sent(clock, pace.Pace("Jira", "a", 6000, 1800), [httpx.Response(429)] * 3 + [OK])
    assert [round(b - a) for a, b in zip(at[:3], at[1:4], strict=True)] == [2, 4, 8]


def test_it_slows_down_before_the_bucket_is_empty(clock):
    r = httpx.Response(200, headers={"X-RateLimit-Limit": "20", "X-RateLimit-Remaining": "3", "X-RateLimit-FillRate": "5", "X-RateLimit-Interval-Seconds": "10", "Retry-After": "0"})
    at = sent(clock, pace.Pace("Confluence", "a", 6000, 20), [r, r, r])
    assert at[2] - at[1] == pytest.approx(2.2, abs=0.05)


def test_the_dashboard_does_not_hang(clock):
    pace.Pace("Confluence", "a", 600, 1800)
    with pytest.raises(pace.Busy, match="Try again in"):
        pace.Pace("Confluence", "a", 600, 20).send(lambda: httpx.Response(429, headers={"Retry-After": "300"}))
    assert clock.now < 1021


def test_a_server_that_never_gives_in_is_reported(clock):
    with pytest.raises(pace.Busy, match="Lower the requests per minute"):
        pace.Pace("Jira", "a", 600, 1800).send(lambda: httpx.Response(429))


def limit(w, monkeypatch, after):  # noqa: F811
    """The fake Confluence answers `after` requests and then 429 with a long wait. Set left["n"] to let more through."""
    left, real = {"n": after}, w.fake.atlas.answer

    def answer(path, q):
        if path.startswith("/wiki/"):
            if left["n"] <= 0:
                return 429, {"message": "Rate limit exceeded"}
            left["n"] -= 1
        return real(path, q)
    monkeypatch.setattr(w.fake.atlas, "answer", answer)
    return left


def test_a_read_goes_on_where_it_stopped(w, monkeypatch):  # noqa: F811
    pace._lanes.clear()
    monkeypatch.setattr(pace, "TRIES", 1)
    monkeypatch.setattr(pace.random, "uniform", lambda a, b: 0)
    left = limit(w, monkeypatch, 5)
    w.pick("confluence", "space:DES")
    j = w.c.get(f"{w.url}/picks/confluence").json()["job"]
    assert j["state"] == "retrying" and "too many" in j["error"]
    got = w.titles()
    assert got and len(got) < 4  # what was read is kept
    left["n"] = 1000
    pace._lanes.clear()
    w.fake.atlas.reads.clear()
    w.c.post(f"/api/jobs/{j['id']}/retry"); drain()
    assert len(w.titles()) == 4 and view(w, j["id"])["state"] == "done"
    files = {x for x in w.fake.atlas.reads if x.endswith("/child/attachment")}
    assert len(files) == 4 - len(got)
    assert any("Going on with the others" in x["text"] for x in view(w, j["id"])["log"])
    w.fake.atlas.reads.clear()
    w.c.post(f"{w.url}/sync/confluence"); drain()  # a new read looks at all of them again
    assert len({x for x in w.fake.atlas.reads if x.endswith("/child/attachment")}) == 4


def test_a_cancelled_read_goes_on_when_it_is_run_again(w, monkeypatch):  # noqa: F811
    pace._lanes.clear()
    real, seen = worker.wiki.add_source, []

    def stop(pid, d):
        seen.append(d.title)
        if len(seen) == 2:
            with session() as s:
                jid = s.query(Job).filter(Job.status == "running").one().id
            assert jobs.cancel(jid)
        return real(pid, d)
    monkeypatch.setattr(worker.wiki, "add_source", stop)
    w.pick("confluence", "space:DES")
    j = w.c.get(f"{w.url}/picks/confluence").json()["job"]
    assert j["state"] == "cancelled" and "retry" in j["can"] and len(w.titles()) == 2
    w.c.post(f"/api/jobs/{j['id']}/retry"); drain()
    assert len(w.titles()) == 4 and len(seen) == 4 and len(set(seen)) == 4


def test_the_speed_is_a_setting(w):  # noqa: F811
    w.c.patch(w.url, json={"settings": {"knowledge": {"confluence_rate": 30}}})
    assert w.c.get(f"{w.url}/picks/confluence").json()["rate"] == 30 and w.c.get(f"{w.url}/picks/jira").json()["rate"] == 300
    assert w.c.patch(w.url, json={"settings": {"knowledge": {"confluence_rate": 0}}}).status_code == 422
