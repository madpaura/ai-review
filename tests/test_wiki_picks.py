"""Picking in the Confluence and Jira trees, clearing, pictures, and steering jobs. No container needed."""
import re
import shutil
import threading
import time

import httpx
import pytest
from fakes import DRAWIO, Fake, drawing, make_repo, sh
from fastapi.testclient import TestClient
from sqlalchemy import select

from ai_review import api, jobs, worker
from ai_review.db import Job, JobLog, Picture, ServerSettings, Source, WikiPage, session
from ai_review.knowledge import drawio, pictures, sources, wiki
from ai_review.schema import Images


def drain() -> None:
    while jobs.run_one(worker.HANDLERS):
        pass


class World:
    def __init__(self, fake, c, pid):
        self.fake, self.c, self.pid, self.url = fake, c, pid, f"/api/projects/{pid}"

    def pick(self, kind, node, trail=(), mode="tree", title=""):
        r = self.c.post(f"{self.url}/picks/{kind}", json={"items": [{"node": node, "title": title or node, "trail": list(trail)}], "mode": mode})
        assert r.status_code == 200, r.text
        drain()

    def clear(self, kind, node, trail=(), dry=False):
        return self.c.post(f"{self.url}/clear/{kind}", json={"items": [{"node": node, "title": node, "trail": list(trail)}], "dry": dry}).json()

    def titles(self, kind="confluence"):
        return sorted(s["title"] for s in self.c.get(f"{self.url}/wiki").json()["sources"] if s["kind"] == kind)

    def rows(self, kind, node=""):
        return self.c.get(f"{self.url}/browse/{kind}", params={"node": node}).json()["rows"]

    def build(self):
        self.c.post(f"{self.url}/build-wiki")
        drain()


@pytest.fixture
def w(tmp_path, monkeypatch):
    fake = Fake(tmp_path, make_repo(tmp_path))
    with session() as s:
        s.query(Job).delete()
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as c:
        c.post("/api/login", json={"name": "admin", "password": "test-password"})
        c.put("/api/llm", json={"settings": {"base_url": fake.url}, "key": "k"})
        p = c.post("/api/projects", json={"name": "Docs", "provider": "github", "repo": "acme/firmware", "settings": {"api_url": fake.url + "/api/v3", "knowledge": {"confluence_url": fake.url + "/wiki", "jira_url": fake.url}},
                                          "secrets": {"token": "t", "confluence_token": "conf", "jira_token": "own"}}).json()
        yield World(fake, c, p["id"])
        c.delete(f"/api/projects/{p['id']}")
    with session() as s:
        if row := s.get(ServerSettings, 1):
            s.delete(row)
    fake.server.shutdown()


ARCH = ("space:DES", "77")


def test_the_tree_is_shown_one_level_at_a_time(w):
    assert [(r["id"], r["title"], r["below"]) for r in w.rows("confluence")] == [("space:DES", "Design", True), ("space:OPS", "Operations", True)]
    assert [(r["id"], r["below"], r["status"]) for r in w.rows("confluence", "space:DES")] == [("77", True, ""), ("80", False, "")]
    assert [r["id"] for r in w.rows("jira")] == ["project:FW"]
    assert [r["id"] for r in w.rows("jira", "project:FW")] == ["FW-8", "loose:FW"]
    assert [r["id"] for r in w.rows("jira", "FW-8")] == ["FW-9"] and [r["id"] for r in w.rows("jira", "loose:FW")] == ["FW-7"]
    assert w.c.get(f"{w.url}/browse/confluence", params={"node": "../../x"}).status_code == 422
    w.fake.atlas.down.add("confluence")
    r = w.c.get(f"{w.url}/browse/confluence")
    assert r.status_code == 502 and "503" in r.json()["detail"]


def test_a_page_a_subtree_or_a_space_can_be_picked(w):
    w.pick("confluence", "77", ["space:DES"], "one")
    assert w.titles() == ["Timing budget"]
    w.pick("confluence", "78", ARCH)
    assert w.titles() == ["Architecture", "Frame format", "Timing budget"]
    rows = {r["id"]: r for r in w.rows("confluence", "space:DES")}
    assert rows["77"]["status"] == "new" and rows["77"]["inside"] == 2 and not rows["80"]["status"]
    w.pick("confluence", "space:DES")
    picks = w.c.get(f"{w.url}/picks/confluence").json()["picks"]
    assert [(p["node"], p["mode"], p["documents"]) for p in picks] == [("space:DES", "tree", 4)]  # the space takes the smaller picks in
    assert w.titles("jira") == []


def test_clearing_a_subtree_sticks_and_can_be_undone(w):
    w.pick("confluence", "space:DES")
    assert w.clear("confluence", "78", ARCH, dry=True)["documents"] == 2 and len(w.titles()) == 4
    assert w.clear("confluence", "78", ARCH)["documents"] == 2
    w.c.post(f"{w.url}/sync/confluence"); drain()
    assert w.titles() == ["Holidays", "Timing budget"]  # the next read does not bring it back
    assert next(r for r in w.rows("confluence", "77") if r["id"] == "78")["mode"] == "none"
    w.pick("confluence", "79", [*ARCH, "78"], "one")
    assert w.titles() == ["Frame format", "Holidays", "Timing budget"]
    w.pick("confluence", "78", ARCH)
    assert len(w.titles()) == 4
    assert w.c.post(f"{w.url}/clear/confluence", json={}).json()["documents"] == 4
    assert w.titles() == [] and w.c.get(f"{w.url}/picks/confluence").json()["picks"] == []


def test_new_pages_below_a_pick_come_in_and_other_places_do_not(w):
    w.pick("confluence", "77", ["space:DES"])
    w.fake.atlas.pages["81"] = ["DES", "77", "New page", "<p>x</p>"]
    w.fake.atlas.pages["82"] = ["DES", "", "Elsewhere", "<p>x</p>"]
    w.c.post(f"{w.url}/sync/confluence"); drain()
    assert "New page" in w.titles() and "Elsewhere" not in w.titles()


def test_jira_has_its_own_tree_and_queries(w):
    w.pick("jira", "FW-8", ["project:FW"])
    assert w.titles("jira") == ["FW-8 Safer parsing", "FW-9 Limit names"] and w.titles() == []
    w.pick("jira", "query:labels = design")
    assert w.clear("jira", "query:labels = design")["documents"] == 0  # the epic still names it
    assert w.clear("jira", "FW-9", ["project:FW", "FW-8"])["documents"] == 1
    w.c.post(f"{w.url}/sync/jira"); drain()
    assert w.titles("jira") == ["FW-8 Safer parsing"]
    w.pick("jira", "query:sprint = 4")
    bad = next(p for p in w.c.get(f"{w.url}/picks/jira").json()["picks"] if p["node"].startswith("query:"))
    assert "does not exist" in bad["note"]
    w.pick("jira", "project:FW")
    assert len(w.titles("jira")) == 3


def test_what_came_only_from_a_cleared_page_leaves_the_wiki(w):
    w.pick("confluence", "space:DES")
    ids = {s["title"]: s["id"] for s in w.c.get(f"{w.url}/wiki").json()["sources"]}
    with session() as s:
        for slug, src, locked in (("only", ["Holidays"], False), ("both", ["Holidays", "Timing budget"], False), ("mine", ["Holidays"], True), ("other", ["Timing budget"], False)):
            s.add(WikiPage(project_id=w.pid, slug=slug, title=slug, body="x", rules=[], source_ids=[ids[x] for x in src], locked=locked))
        for row in s.scalars(select(Source).where(Source.project_id == w.pid)):
            row.status = "compiled"
    want = {"documents": 1, "deleted": 1, "rewritten": 1, "kept": 1}
    assert w.c.delete(f"/api/sources/{ids['Holidays']}?dry=true").json() == want
    assert w.clear("confluence", "80", ["space:DES"]) == want
    d = w.c.get(f"{w.url}/wiki").json()
    assert {p["slug"] for p in d["pages"]} == {"mine", "other"}
    assert [s["title"] for s in d["sources"] if s["status"] == "new"] == ["Timing budget"]  # written again from what is left
    w.c.post(f"{w.url}/clear-wiki")
    d = w.c.get(f"{w.url}/wiki").json()
    assert not d["pages"] and not d["sources"]


def test_a_page_cleared_while_it_is_read_does_not_come_back(w):
    doc = sources.Doc("confluence", "80", "Holidays", "x", trail=["space:DES"])
    assert wiki.add_source(w.pid, doc) == (0, False)  # nothing picks it any more
    assert not w.titles()


# ---- diagrams and pictures -------------------------------------------------------------------

def test_a_drawio_diagram_becomes_text():
    text = drawio.to_text(DRAWIO, "overview")
    assert "Sensor task" in text and re.search(r"Sensor task.*->.*Frame parser.*raw frames", text)
    assert drawio.to_text(drawing(), "plain picture") is None
    with pytest.raises(ValueError):
        drawio.to_text(b"<mxfile><diagram>", "cut off")
    with pytest.raises(ValueError):
        drawio.to_text(b'<!DOCTYPE x [<!ENTITY a "b">]><mxfile/>', "bomb")


def test_pictures_go_only_to_the_vision_model(w):
    w.pick("confluence", "78", ARCH)
    sid = next(s["id"] for s in w.c.get(f"{w.url}/wiki").json()["sources"] if s["title"] == "Architecture")
    text = lambda: w.c.get(f"/api/sources/{sid}").json()["text"]  # noqa: E731
    assert "Sensor task" in text() and "not read" in text()
    w.build()  # no vision model is set: the document goes in, and the page says what is missing
    d = w.c.get(f"{w.url}/wiki").json()
    assert d["build"]["unread"] == 1 and "no vision model" in next(s["note"] for s in d["sources"] if s["id"] == sid)
    assert not w.fake.eye_calls and "data:image" not in str(w.fake.prompts)

    r = w.c.put("/api/images", json={"settings": {"base_url": w.fake.url + "/v1", "model": "qwen-vl"}, "keys": {"vision": "eye-key"}})
    assert r.status_code == 200 and "eye-key" not in w.c.get("/api/images").text
    r = w.c.post("/api/images/test").json()
    assert r["ok"], r
    n = len(w.fake.eye_calls)
    assert w.c.post(f"{w.url}/read-pictures").json()["documents"] == 1
    w.build()
    assert len(w.fake.eye_calls) == n + 1 and "MCU -> CAN transceiver: SPI" in text()
    assert "MCU -> CAN transceiver: SPI" in str(w.fake.prompts[-1]["messages"][0]["content"]) and w.c.get(f"{w.url}/wiki").json()["build"]["unread"] == 0
    assert w.fake.auth["/v1/chat/completions"]["Authorization"] == "Bearer eye-key" and w.fake.auth["/v1/messages"]["Authorization"] == "Bearer k"

    # the same picture is not read twice; a new version is
    w.fake.atlas.pages["78"][3] += "<p>More.</p>"
    w.c.post(f"{w.url}/sync/confluence"); drain(); w.build()
    assert len(w.fake.eye_calls) == n + 1
    w.fake.atlas.files["78"]["board.png"][1:3] = [2, drawing("GATEWAY")]
    w.c.post(f"{w.url}/sync/confluence"); drain(); w.build()
    assert len(w.fake.eye_calls) == n + 2
    w.clear("confluence", "78", ARCH)
    with session() as s:
        assert not s.scalars(select(Picture).where(Picture.project_id == w.pid)).all()


# ---- jobs ------------------------------------------------------------------------------------

def view(w, jid):
    return w.c.get(f"/api/jobs/{jid}").json()


def wait(fn, seconds=10):
    end = time.time() + seconds
    while not (got := fn()):
        assert time.time() < end, "it did not happen in time"
        time.sleep(0.02)
    return got


def test_a_build_shows_progress_and_can_be_paused_resumed_and_cancelled(w, monkeypatch):
    w.pick("confluence", "space:DES")
    go, inside, seen = threading.Semaphore(0), threading.Semaphore(0), []

    def slow(llm, sid, reader=None):
        inside.release()
        go.acquire(timeout=10)
        seen.append(sid)
        with session() as s:
            s.get(Source, sid).status = "compiled"
    monkeypatch.setattr(worker.wiki, "compile_source", slow)
    w.c.post(f"{w.url}/build-wiki")
    jid = w.c.get(f"{w.url}/wiki").json()["build"]["job"]["id"]
    assert view(w, jid)["state"] == "queued"
    run = lambda: (t := threading.Thread(target=drain), t.start())[0]  # noqa: E731
    t = run()
    inside.acquire(timeout=10); go.release(); inside.acquire(timeout=10)
    v = view(w, jid)
    assert (v["state"], v["done"], v["total"], set(v["can"])) == ("running", 1, 4, {"pause", "cancel"}) and v["log"]
    assert w.c.post(f"/api/jobs/{jid}/pause").json()["state"] == "pausing"
    go.release(); t.join(10)
    v = view(w, jid)
    assert v["state"] == "paused" and len(seen) == 2 and not v["active"] and "resume" in v["can"]
    assert not jobs.run_one(worker.HANDLERS)  # paused means paused
    w.c.post(f"/api/jobs/{jid}/resume")
    t = run()
    inside.acquire(timeout=10)
    v = view(w, jid)
    assert (v["done"], v["total"]) == (2, 4)  # it goes on, and does not start over
    assert w.c.post(f"/api/jobs/{jid}/cancel").json()["state"] == "cancelling"
    go.release(); t.join(10)
    v = view(w, jid)
    assert v["state"] == "cancelled" and len(set(seen)) == 3 and "retry" in v["can"]
    last = v["log"][-1]
    assert "Cancelled" in last["text"] and w.c.get(f"/api/jobs/{jid}?after={last['id']}").json()["log"] == []
    assert w.c.post(f"/api/jobs/{jid}/pause").status_code == 409


def test_a_failure_is_told_and_can_be_tried_again(w):
    w.fake.atlas.down.add("confluence")
    w.pick("confluence", "space:DES")
    j = w.c.get(f"{w.url}/picks/confluence").json()["job"]
    assert j["state"] == "retrying" and "503" in j["error"] and j["next_try"]
    assert any(x["level"] == "error" for x in view(w, j["id"])["log"])
    w.fake.atlas.down.clear()
    w.c.post(f"/api/jobs/{j['id']}/retry"); drain()
    assert w.c.get(f"{w.url}/picks/confluence").json()["job"]["state"] == "done" and len(w.titles()) == 4
    assert any(x["id"] == j["id"] for x in w.c.get(f"/api/jobs?project={w.pid}").json())


def test_one_service_being_away_does_not_hold_up_the_other(w):
    w.pick("confluence", "80", ["space:DES"], "one")
    w.pick("jira", "FW-7", ["project:FW", "loose:FW"], "one")
    w.fake.atlas.down.add("confluence")
    w.fake.atlas.issues["FW-7"][1] = "Changed."
    jobs.enqueue(w.pid, "wiki", "wiki", {"sync": True}); drain()
    st = {s["title"]: s["status"] for s in w.c.get(f"{w.url}/wiki").json()["sources"]}
    assert st == {"Holidays": "compiled", "FW-7 Filter the sensor": "compiled"}
    with session() as s:
        assert "Changed." in s.scalar(select(Source.text).where(Source.project_id == w.pid, Source.kind == "jira"))


def test_viewers_see_jobs_but_cannot_steer_them(w):
    w.pick("confluence", "80", ["space:DES"], "one")
    jid = w.c.get(f"{w.url}/picks/confluence").json()["job"]["id"]
    w.c.post("/api/users", json={"name": "viv", "password": "a-long-password", "role": "viewer"})
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as v:
        assert v.get(f"/api/jobs/{jid}").status_code == 401
        v.post("/api/login", json={"name": "viv", "password": "a-long-password"})
        assert v.get(f"/api/jobs/{jid}").status_code == 200
        for call in (f"/api/jobs/{jid}/retry", f"{w.url}/clear-wiki", f"{w.url}/clear/jira", f"{w.url}/picks/jira", f"{w.url}/sync/jira", f"{w.url}/read-pictures", "/api/images/test"):
            assert v.post(call, json={}).status_code == 403, call
        assert v.put(f"{w.url}/branch", json={"branch": "x"}).status_code == 403 and v.get(f"{w.url}/browse/jira").status_code == 403


def test_deleting_a_project_removes_its_logs(w):
    w.pick("confluence", "80", ["space:DES"], "one")
    w.c.delete(w.url)
    with session() as s:
        assert not s.scalars(select(JobLog).join(Job, Job.id == JobLog.job_id, isouter=True).where(Job.id.is_(None))).all()


# ---- the branch of the code graph ------------------------------------------------------------

def test_the_graph_is_built_from_the_chosen_branch(w):
    src = w.fake.repo["src"]
    sh("git", "checkout", "-q", "-b", "develop", "main", cwd=src)
    (src / "src" / "extra.c").write_text("int only_on_develop(int a)\n{\n    return a + 1;\n}\n")
    sh("git", "add", "-A", cwd=src); sh("git", "commit", "-qm", "extra", cwd=src); sh("git", "push", "-q", str(w.fake.repo["bare"]), "develop", cwd=src)
    b = w.c.get(f"{w.url}/branches").json()
    assert b["default"] == "main" and set(b["branches"]) == {"main", "develop", "FW-7-filter"}
    w.c.put(f"{w.url}/branch", json={"branch": ""}); drain()
    g = w.c.get(f"{w.url}/graph?q=only_on_develop").json()
    assert g["built_from"] == "main" and not g["hits"] and g["nodes"] and g["job"]["state"] == "done"
    w.c.put(f"{w.url}/branch", json={"branch": "develop"}); drain()
    g = w.c.get(f"{w.url}/graph?q=only_on_develop").json()
    assert (g["branch"], g["built_from"]) == ("develop", "develop") and g["hits"]
    assert w.c.put(f"{w.url}/branch", json={"branch": "--upload-pack=x"}).status_code == 422
    r = w.c.put(f"{w.url}/branch", json={"branch": "gone"})
    if r.status_code == 200:
        drain()
        assert "gone" in w.c.get(f"{w.url}/graph").json()["job"]["error"]


def test_the_graph_builder_is_a_setting(w):
    def built():
        w.c.put(f"{w.url}/branch", json={"branch": ""}); drain()
        with session() as s:
            return s.scalars(select(JobLog.text).where(JobLog.text.contains("Built with")).order_by(JobLog.id.desc())).first(), w.c.get(f"{w.url}/graph").json()
    line, before = built()
    assert line.endswith("Built with Python.")
    assert w.c.patch(w.url, json={"settings": {"features": {"blood_graph": True}}}).status_code == 200
    line, after = built()
    assert line.endswith("Built with Blood." if shutil.which("ai-review-graph") else "Built with Python.")
    assert (after["nodes"], after["edges"]) == (before["nodes"], before["edges"]) and after["job"]["state"] == "done"


def test_attachments_never_take_the_token_elsewhere(monkeypatch):
    seen = []

    def answer(q):
        seen.append(q)
        if q.url.path == "/rest/api/space":
            return httpx.Response(200, json={"results": []})
        return httpx.Response(302, headers={"location": "https://evil.example/x"})
    monkeypatch.setattr(sources.net, "client", lambda **k: httpx.Client(transport=httpx.MockTransport(answer), **k))
    s = sources.Site("confluence", "https://c.example", None, "pat")
    with pytest.raises(RuntimeError):
        s.download("/download/attachments/1/a.png")
    with pytest.raises(RuntimeError):
        s.download("https://evil.example/a.png")
    assert {q.url.host for q in seen} == {"c.example"}


def test_docling_reads_the_words(monkeypatch):
    def answer(q):
        assert q.url.path == "/v1/convert/file" and q.headers["x-api-key"] == "k" and b"picture.png" in q.read()
        return httpx.Response(200, json={"document": {"md_content": "<!-- image -->\nMCU\n\nCAN"}, "status": "success"})
    monkeypatch.setattr(pictures.net, "client", lambda *a, **k: httpx.Client(transport=httpx.MockTransport(answer), headers=k.get("headers")))
    im = Images(docling_url="http://docling:5001/")
    assert pictures.look(None, im, "k", drawing(), "a.png") == "(words only) MCU\n\nCAN"
