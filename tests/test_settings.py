"""What the dashboard sets: the model connection, the logins and the prompts. No container needed."""
import pytest
from fakes import Fake, make_repo
from fastapi.testclient import TestClient

from ai_review import api, jobs, prompts, worker
from ai_review.db import ServerSettings, session
from ai_review.llm import LLM, server
from ai_review.schema import ProjectSettings, Prompts


@pytest.fixture
def world(tmp_path):
    fake = Fake(tmp_path, make_repo(tmp_path))
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as c:
        c.post("/api/login", json={"name": "admin", "password": "test-password"})
        yield fake, c
    with session() as s:
        if row := s.get(ServerSettings, 1):
            s.delete(row)
    fake.server.shutdown()


def test_model_connection(world):
    fake, c = world
    put = lambda key="", **kw: c.put("/api/llm", json={"settings": {"base_url": fake.url, **kw}, "key": key})  # noqa: E731
    assert c.get("/api/llm").json()["key"] == "environment"
    assert put("sk-mine").status_code == 200
    assert "sk-mine" not in c.get("/api/llm").text and c.get("/api/llm").json()["key"] == "saved"
    assert c.post("/api/llm/test").json() == {"name": "AI model", "ok": True, "message": "Connected. claude-opus-5-6 answered."}
    sent = fake.auth["/v1/messages"]
    assert sent["Authorization"] == "Bearer sk-mine" and "fallback" in sent["anthropic-beta"]

    put(key_type="x_api_key", fallback=False)  # an empty key keeps the saved one
    assert c.post("/api/llm/test").json()["ok"]
    sent = fake.auth["/v1/messages"]
    assert sent["X-Api-Key"] == "sk-mine" and not sent["Authorization"] and "fallback" not in (sent["anthropic-beta"] or "")

    put(None, model="claude-sonnet-5-6")
    assert server()[1] == "" and LLM(0, ProjectSettings()).model == "claude-sonnet-5-6"
    assert LLM(0, ProjectSettings(review={"model": "claude-haiku-5-5"})).model == "claude-haiku-5-5"
    assert put(base_url="nonsense").status_code == 422
    c.put("/api/llm", json={"settings": {"base_url": "http://127.0.0.1:9"}, "key": ""})
    r = c.post("/api/llm/test").json()
    assert not r["ok"] and "cannot reach" in r["message"]


def test_connections_and_sync(world):
    fake, c = world
    c.put("/api/llm", json={"settings": {"base_url": fake.url}, "key": "k"})
    know = {"confluence_url": fake.url + "/wiki", "confluence_spaces": ["DES"], "jira_url": fake.url, "jira_jql": "project = FW"}
    body = {"name": "Docs", "provider": "github", "repo": "acme/firmware", "settings": {"api_url": fake.url + "/api/v3", "knowledge": know},
            "secrets": {"token": "t", "atlassian_email": "a@example.com", "atlassian_token": "conf", "jira_token": "own"}}
    p = c.post("/api/projects", json=body).json()
    got = {x["name"]: x for x in c.post(f"/api/projects/{p['id']}/test").json()}
    assert all(x["ok"] for x in got.values()), got
    assert "Review Bot" in got["Jira"]["message"] and "DES" in got["Confluence"]["message"]
    assert fake.auth["/wiki/rest/api/space/DES"]["Authorization"].startswith("Basic ")
    assert fake.auth["/rest/api/2/myself"]["Authorization"] == "Bearer own"

    c.post(f"/api/projects/{p['id']}/sync")
    while jobs.run_one(worker.HANDLERS):
        pass
    wiki = c.get(f"/api/projects/{p['id']}/wiki").json()
    assert {(s["kind"], s["title"], s["status"]) for s in wiki["sources"]} == {("confluence", "Timing budget", "compiled"), ("jira", "FW-9 Limit names", "compiled")}

    # removing Jira's own login goes back to the shared one, and a wrong space is reported
    body["settings"]["knowledge"] = {**know, "confluence_spaces": ["NOPE"]}
    c.put(f"/api/projects/{p['id']}", json={**body, "secrets": {"jira_token": None}})
    got = {x["name"]: x for x in c.post(f"/api/projects/{p['id']}/test").json()}
    assert not got["Confluence"]["ok"] and "404" in got["Confluence"]["message"]
    assert fake.auth["/rest/api/2/myself"]["Authorization"].startswith("Basic ")


def test_prompts():
    assert set(prompts.DEFAULTS) == set(prompts.FIXED) == set(Prompts.model_fields)
    assert prompts.system(Prompts(), "chat").startswith(prompts.DEFAULTS["chat"])
    mine = prompts.system(Prompts(review="Be brief."), "review")
    assert mine == f"Be brief.\n\n{prompts.FIXED['review']}"
