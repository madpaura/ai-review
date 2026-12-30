"""Groups, the statistics of each level, separate settings, clearing reviews, deleting projects, and upgrading an old database."""
import sqlite3
import subprocess
import sys
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from ai_review import api, db, gitops, security, worker
from ai_review.db import Delivery, FindingRow, Job, Learning, Project, PullRequest, Run, Source, Usage, now, session
from ai_review.pipeline import open_project


@pytest.fixture
def c():
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as c:
        c.post("/api/login", json={"name": "admin", "password": "test-password"})
        for p in c.get("/api/projects").json():  # what other tests left
            c.delete(f"/api/projects/{p['id']}")
        for g in c.get("/api/groups").json():
            c.delete(f"/api/groups/{g['id']}")
        yield c


def project(c, name, **kw):
    r = c.post("/api/projects", json={"name": name, "provider": "github", "repo": "a/b", **kw})
    assert r.status_code == 200, r.text
    return r.json()


def history(pid, verdict="pass", cost=1.0):
    """One reviewed pull request that is open and one that is merged, with a finding each."""
    with session() as s:
        for n, state in ((1, "open"), (2, "merged")):
            s.add(pr := PullRequest(project_id=pid, number=n, title=f"PR {n}", state=state, summary_comment_id=f"c{n}", paused=n == 1, closed_at=now() if n == 2 else None))
            s.flush()
            s.add(r := Run(project_id=pid, pr_id=pr.id, head_sha="a" * 40, status="done", verdict=verdict, created_at=now() - timedelta(minutes=5), finished_at=now()))
            s.flush()
            s.add(FindingRow(run_id=r.id, pr_id=pr.id, project_id=pid, fingerprint=f"f{n}", tool="t", rule="r", category="bug", severity="high", message="m"))
        s.add(Usage(project_id=pid, purpose="review", model="m", cost_usd=cost))
        s.add(Learning(project_id=pid, text="keep me"))
        s.add(Source(project_id=pid, kind="upload", external_id="x", title="x", text="x", digest="d"))
        s.add(Job(project_id=pid, kind="review", status="failed", error="boom"))


def count(t, pid):
    with session() as s:
        return s.scalar(select(func.count()).select_from(t).where(t.project_id == pid))


def test_three_levels(c):
    g = c.post("/api/groups", json={"name": "Firmware"}).json()["id"]
    assert c.post("/api/groups", json={"name": "Firmware"}).status_code == 409
    a, b, lone = project(c, "A", group_id=g), project(c, "B", group_id=g), project(c, "Lone")
    for p, v in ((a, "pass"), (b, "fail"), (lone, "pass")):
        history(p["id"], v)
    m = lambda q="": c.get(f"/api/metrics?{q}").json()  # noqa: E731
    reviews = lambda q="": m(q)["kpi"]["reviews"]  # noqa: E731
    assert [reviews(), reviews(f"group={g}"), reviews("group=0"), reviews(f"project={a['id']}")] == [6, 4, 2, 2]
    assert m(f"group={g}")["kpi"]["pass_rate"] == 50 and m(f"group={g}")["kpi"]["cost"] == 2
    parts = {x["id"]: x for x in m()["projects"]}
    assert parts[b["id"]] == {"id": b["id"], "reviews": 2, "passed": 0, "failed": 0, "raised": 2, "fixed": 0, "dismissed": 0, "open_blocking": 2, "cost": 1.0}
    runs = lambda q="": c.get(f"/api/runs?{q}").json()  # noqa: E731
    assert {r["project"] for r in runs(f"group={g}")["runs"]} == {"A", "B"} and len(runs(f"project={lone['id']}")["failed"]) == 1
    assert len(runs()["failed"]) == 3

    c.patch(f"/api/projects/{b['id']}", json={"group_id": None})
    assert reviews(f"group={g}") == 2 and reviews("group=0") == 4
    c.patch(f"/api/projects/{a['id']}", json={"name": "A2"})  # says nothing about the group, so it stays
    assert {p["name"]: p["group_id"] for p in c.get("/api/projects").json()} == {"A2": g, "B": None, "Lone": None}
    assert c.patch(f"/api/projects/{a['id']}", json={"group_id": 999}).status_code == 404
    empty = c.post("/api/groups", json={"name": "Empty"}).json()["id"]
    assert reviews(f"group={empty}") == 0
    c.delete(f"/api/groups/{g}")
    assert reviews("group=0") == 6 and len(c.get("/api/projects").json()) == 3


def test_numbers_of_the_period_before(c):
    p = project(c, "A")
    history(p["id"], "pass")
    m = lambda: c.get(f"/api/metrics?project={p['id']}&days=7").json()  # noqa: E731
    assert m()["before"] == {"reviews": 0, "pass_rate": None, "median_seconds": None, "median_hours_to_merge": None, "cost": 0}
    assert sum(m()["reviews"]) == sum(m()["passed"]) == 2 and len(m()["reviews"]) == 7
    assert {r["pr_state"] for r in c.get("/api/runs").json()["runs"]} == {"open", "merged"}
    with session() as s:
        for r in s.scalars(select(Run).where(Run.project_id == p["id"])):
            r.created_at, r.finished_at = r.created_at - timedelta(days=8), r.finished_at - timedelta(days=8)
        for u in s.scalars(select(Usage).where(Usage.project_id == p["id"])):
            u.created_at -= timedelta(days=8)
    assert m()["kpi"]["reviews"] == 0 and m()["before"] | {"median_hours_to_merge": None} == {"reviews": 2, "pass_rate": 100, "median_seconds": 300, "median_hours_to_merge": None, "cost": 1}


def test_the_dashboard_brings_all_its_files(c):
    page = c.get("/")
    assert "font-src 'self'" in page.headers["content-security-policy"]
    for name, kind in {"app.js": "javascript", "ui.js": "javascript", "charts.js": "javascript", "style.css": "css", "inter.woff2": "font"}.items():
        r = c.get("/" + name)
        assert r.status_code == 200 and kind in r.headers["content-type"] and r.headers["cache-control"] == "no-cache", name
    assert c.get("/index.html").status_code == 404


def test_clear_reviews(c):
    a, b = project(c, "A"), project(c, "B")
    history(a["id"]); history(b["id"])
    url = f"/api/projects/{a['id']}/reviews"
    with session() as s:
        s.add(j := Job(project_id=a["id"], kind="review", status="running", claimed_at=now()))
    assert c.delete(url).status_code == 409 and count(Run, a["id"]) == 2
    with session() as s:
        s.get(Job, j.id).status = "done"
    assert c.delete(url).json() == {"removed": 2}
    assert [count(t, a["id"]) for t in (Run, FindingRow, Job, PullRequest)] == [0, 0, 0, 1]
    with session() as s:
        left = s.scalar(select(PullRequest).where(PullRequest.project_id == a["id"]))
    assert left.state == "open" and left.paused and left.summary_comment_id == "c1"
    assert [count(t, a["id"]) for t in (Usage, Learning, Source)] == [1, 1, 1]
    assert [count(t, b["id"]) for t in (Run, FindingRow, PullRequest)] == [2, 2, 2]
    k = c.get(f"/api/metrics?project={a['id']}").json()["kpi"]
    assert k["reviews"] == k["raised"] == 0 and k["median_hours_to_merge"] is None and k["cost"] == 1


def test_delete_project(c):
    new, old, other = project(c, "New"), project(c, "Old"), project(c, "Other")
    history(old["id"]); history(other["id"])
    with session() as s:
        s.add_all([Delivery(id=f"{old['id']}:x"), Delivery(id=f"{other['id']}:x")])
    for p in (old, other):
        gitops.mirror(p["id"])
    assert c.delete(f"/api/projects/{new['id']}").status_code == 200  # never reviewed
    assert c.delete(f"/api/projects/{old['id']}").status_code == 200
    assert [p["name"] for p in c.get("/api/projects").json()] == ["Other"]
    assert not any(count(t, old["id"]) for t in (Run, FindingRow, PullRequest, Job, Usage, Learning, Source))
    with session() as s:
        assert not s.get(Delivery, f"{old['id']}:x") and s.get(Delivery, f"{other['id']}:x")
    assert set(gitops.mirrors()) & {old["id"], other["id"]} == {other["id"]}
    gitops.mirror(9999)
    worker.sweep()
    assert 9999 not in gitops.mirrors() and other["id"] in gitops.mirrors()


def test_only_administrators_change_things(c):
    p, g = project(c, "A"), c.post("/api/groups", json={"name": "G"}).json()["id"]
    c.post("/api/users", json={"name": "viewer", "password": "viewer-password"})
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as v:
        v.post("/api/login", json={"name": "viewer", "password": "viewer-password"})
        assert v.get("/api/groups").status_code == v.get("/api/projects").status_code == 200
        calls = [("POST", "/groups", {"name": "x"}), ("PUT", f"/groups/{g}", {"name": "x"}), ("DELETE", f"/groups/{g}", None), ("PATCH", f"/projects/{p['id']}", {}), ("DELETE", f"/projects/{p['id']}", None),
                 ("DELETE", f"/projects/{p['id']}/reviews", None), ("POST", f"/projects/{p['id']}/webhook-secret", None), ("POST", f"/projects/{p['id']}/test", None), ("GET", "/certificates", None), ("POST", "/certificates", {"pem": "x"})]
        assert {v.request(m, "/api" + u, json=d).status_code for m, u, d in calls} == {403}


def secrets_of(pid):
    with session() as s:
        return security.unseal(s.get(Project, pid).secrets)


def test_each_service_has_its_own_settings(c):
    p = project(c, "A", secrets={"token": "gh", "confluence_token": "conf", "jira_token": "jira"}, settings={"knowledge": {"confluence_url": "https://c.example", "jira_url": "https://j.example"}, "api_url": "https://ghe.example/api/v3"})
    url = f"/api/projects/{p['id']}"
    c.patch(url, json={"settings": {"knowledge": {"jira_url": "https://j2.example"}}, "secrets": {"jira_token": "new"}})
    v = c.get(url).json()
    assert v["settings"]["knowledge"]["confluence_url"] == "https://c.example" and v["settings"]["knowledge"]["jira_url"] == "https://j2.example"
    assert secrets_of(p["id"]) | {"webhook_secret": ""} == {"token": "gh", "confluence_token": "conf", "jira_token": "new", "webhook_secret": ""}
    assert "gh" not in v["secrets"].values() and v["secrets"]["token"] is True

    # another host: the old host's token and address must not follow
    assert c.patch(url, json={"provider": "bitbucket_dc", "repo": "FW/x"}).status_code == 422  # needs an address
    c.patch(url, json={"provider": "bitbucket_cloud", "repo": "team/x", "secrets": {"email": "a@example.com"}})
    held, v = secrets_of(p["id"]), c.get(url).json()
    assert "token" not in held and held["email"] == "a@example.com" and held["confluence_token"] == "conf" and v["settings"]["api_url"] == ""

    old = held["webhook_secret"]
    new = c.post(url + "/webhook-secret").json()["webhook_secret"]
    assert new != old and secrets_of(p["id"])["webhook_secret"] == new
    assert c.patch(url, json={"secrets": {"webhook_secret": None}}).status_code == 422
    assert c.patch(url, json={"settings": {"review": {"nope": 1}}}).status_code == 422


def test_webhook_page_shows_the_last_event(c):
    p = project(c, "A", secrets={"webhook_secret": "s"})
    url = f"/api/projects/{p['id']}"
    assert c.get(url).json()["last_event"] is None
    import hashlib
    import hmac
    r = c.post(f"/hooks/{p['slug']}", content=b"{}", headers={"X-GitHub-Event": "ping", "X-GitHub-Delivery": "d1", "X-Hub-Signature-256": "sha256=" + hmac.new(b"s", b"{}", hashlib.sha256).hexdigest()})
    assert r.json() == {"status": "ignored"} and c.get(url).json()["last_event"]


def test_shared_login_is_split(c):
    p = project(c, "A")
    def hold(**kw):
        with session() as s:
            s.get(Project, p["id"]).secrets = security.seal({"webhook_secret": "w", **kw})
        got = open_project(p["id"])[2]
        got.pop("webhook_secret")
        return got
    both = {"confluence_email": "a@x", "confluence_token": "t", "jira_email": "a@x", "jira_token": "t"}
    assert hold(atlassian_email="a@x", atlassian_token="t") == both
    got = hold(atlassian_email="a@x", atlassian_token="t", jira_token="own")
    assert got == {"confluence_email": "a@x", "confluence_token": "t", "jira_token": "own"}  # Jira's own token never had this email
    c.patch(f"/api/projects/{p['id']}", json={"secrets": {"jira_token": None}})
    assert secrets_of(p["id"]) == {"webhook_secret": "w", "confluence_email": "a@x", "confluence_token": "t"}


def test_an_older_database_is_upgraded(tmp_path):
    f = tmp_path / "old.db"
    with sqlite3.connect(f) as s:
        s.execute("CREATE TABLE projects (id INTEGER PRIMARY KEY, slug VARCHAR(60) UNIQUE, name VARCHAR(120), provider VARCHAR(20), repo VARCHAR(200), enabled BOOLEAN, settings JSON, secrets TEXT, created_at DATETIME, graph_sha VARCHAR(40))")
        s.execute("INSERT INTO projects VALUES (1, 'a', 'Old one', 'github', 'a/b', 1, '{}', '', '2026-01-01 00:00:00', '')")
    code = """
from ai_review import db
from sqlalchemy import select
db.init(); db.init()
with db.session() as s:
    p = s.scalar(select(db.Project)); assert (p.name, p.group_id) == ("Old one", None)
    s.add(g := db.Group(name="G")); s.flush(); p.group_id = g.id
"""
    env = {"PATH": "/usr/bin", "AI_REVIEW_DATA_DIR": str(tmp_path), "AI_REVIEW_DATABASE_URL": f"sqlite:///{f}"}
    subprocess.run([sys.executable, "-c", code], check=True, env=env, cwd=db.__file__.rsplit("/", 2)[0])


def test_typed_spaces_and_queries_become_picks(tmp_path):
    f = tmp_path / "old.db"
    with sqlite3.connect(f) as s:
        s.execute("CREATE TABLE projects (id INTEGER PRIMARY KEY, slug VARCHAR(60) UNIQUE, name VARCHAR(120), provider VARCHAR(20), repo VARCHAR(200), enabled BOOLEAN, settings JSON, secrets TEXT, created_at DATETIME, graph_sha VARCHAR(40))")
        s.execute("""INSERT INTO projects VALUES (1, 'a', 'A', 'github', 'a/b', 1, '{"knowledge": {"confluence_spaces": ["DES"], "jira_jql": "project = FW", "jira_url": "https://j.example"}}', '', '2026-01-01 00:00:00', '')""")
    code = """
from ai_review import db, scope
from sqlalchemy import select
db.init(); db.init()
with db.session() as s:
    p = s.scalar(select(db.Project))
    assert p.settings == {"knowledge": {"jira_url": "https://j.example"}} and scope.of(p)
    assert [(x.kind, x.node, x.mode) for x in s.scalars(select(db.Pick).order_by(db.Pick.id))] == [("confluence", "space:DES", "tree"), ("jira", "query:project = FW", "tree")]
"""
    env = {"PATH": "/usr/bin", "AI_REVIEW_DATA_DIR": str(tmp_path), "AI_REVIEW_DATABASE_URL": f"sqlite:///{f}"}
    subprocess.run([sys.executable, "-c", code], check=True, env=env, cwd=db.__file__.rsplit("/", 2)[0])
