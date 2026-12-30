"""What the dashboard sets: the model connection, the logins and the prompts. No container needed."""
import pytest
from fakes import Fake, make_repo
from fastapi.testclient import TestClient
from sqlalchemy import select

from ai_review import api, jobs, prompts, worker
from ai_review.db import Project, ServerSettings, Usage, session
from ai_review.knowledge.wiki import Pages
from ai_review.llm import LLM, Tool, server
from ai_review.openai_api import find_json, strict_schema
from ai_review.review import Review, Verdicts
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
    assert c.get("/api/llm").json()["keys"]["anthropic"] == "environment"
    assert put("sk-mine").status_code == 200
    assert "sk-mine" not in c.get("/api/llm").text and c.get("/api/llm").json()["keys"]["anthropic"] == "saved"
    assert c.post("/api/llm/test").json() == {"name": "Language model", "ok": True, "message": "Connected. claude-opus-5-6 answered."}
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
            "secrets": {"token": "t", "confluence_email": "a@example.com", "confluence_token": "conf", "jira_token": "own"}}
    p = c.post("/api/projects", json=body).json()
    got = {x["name"]: x for x in c.post(f"/api/projects/{p['id']}/test").json()}
    assert all(x["ok"] for x in got.values()), got
    assert "Review Bot" in got["Jira"]["message"] and "DES" in got["Confluence"]["message"]
    assert fake.auth["/wiki/rest/api/space/DES"]["Authorization"].startswith("Bearer conf")  # a personal token is tried first on a server that is not Cloud
    assert fake.auth["/rest/api/2/myself"]["Authorization"] == "Bearer own"

    c.post(f"/api/projects/{p['id']}/sync")
    while jobs.run_one(worker.HANDLERS):
        pass
    state = c.get(f"/api/projects/{p['id']}/wiki").json()["build"]
    assert state["waiting"] == 2 and state["remote"] and not state["built_at"]
    c.post(f"/api/projects/{p['id']}/build-wiki")
    while jobs.run_one(worker.HANDLERS):
        pass
    wiki = c.get(f"/api/projects/{p['id']}/wiki").json()
    assert {(s["kind"], s["title"], s["status"]) for s in wiki["sources"]} == {("confluence", "Timing budget", "compiled"), ("jira", "FW-9 Limit names", "compiled")}

    # removing Jira's login leaves Confluence's alone, and a wrong space is reported
    c.patch(f"/api/projects/{p['id']}", json={"settings": {"knowledge": {"confluence_spaces": ["NOPE"]}}, "secrets": {"jira_token": None}})
    got = {x["name"]: x for x in c.post(f"/api/projects/{p['id']}/test").json()}
    assert not got["Confluence"]["ok"] and "NOPE was not found" in got["Confluence"]["message"]
    assert fake.auth["/rest/api/2/myself"]["Authorization"] is None


def test_prompts():
    assert set(prompts.DEFAULTS) == set(prompts.FIXED) == set(Prompts.model_fields)
    assert prompts.system(Prompts(), "chat").startswith(prompts.DEFAULTS["chat"])
    mine = prompts.system(Prompts(review="Be brief."), "review")
    assert mine == f"Be brief.\n\n{prompts.FIXED['review']}"


@pytest.mark.parametrize("provider,model", [("openai", "gpt-new"), ("compatible", "plain-model")])
def test_openai_formats(world, provider, model):
    fake, c = world
    put = lambda key="", **kw: c.put("/api/llm", json={"settings": {"provider": provider, "model": model, "base_url": fake.url + "/v1", **kw}, "key": key})  # noqa: E731
    c.put("/api/llm", json={"settings": {}, "key": "sk-claude"})
    assert put(price_input=1, price_output=10).status_code == 200
    assert c.get("/api/llm").json()["keys"] == {"anthropic": "saved", "openai": "", "compatible": ""}
    assert c.post("/api/llm/test").json() == {"name": "Language model", "ok": True, "message": f"Connected. {model} answered."}
    path = "/v1/responses" if provider == "openai" else "/v1/chat/completions"
    assert fake.auth[path]["Authorization"] is None  # Claude's key stays with Claude
    put("sk-other", price_input=1, price_output=10)

    with session() as s:
        s.add(p := Project(slug=f"x-{provider}", name="X", provider="github", repo="a/b"))
    seen = []
    kit = [Tool("find_symbol", "Find it.", {"name": "Symbol"}, lambda name: seen.append(name) or "at line 5")]
    fake.garble = True  # the first full answer is broken and gets one more try
    got = LLM(p.id, ProjectSettings()).run("review", "Review.", "a diff", Review, kit)
    assert got.summary.startswith("Adds a moving average") and seen == ["parse_frame"]
    assert fake.auth[path]["Authorization"] == "Bearer sk-other" and not fake.garble
    last = fake.openai_calls[-1]
    assert "tools" not in last and ("text" in last or "response_format" in last)
    results = [m for m in last.get("input") or last["messages"] if m.get("role") == "tool" or m.get("type") == "function_call_output"]
    assert "at line 5" in str(results)
    if provider == "openai":
        assert last["store"] is False and any(i.get("encrypted_content") for i in last["input"]) and last["reasoning"]["effort"] == "high"
    else:
        assert "reasoning_effort" not in last  # refused once, then left out
    with session() as s:
        use = s.scalars(select(Usage).where(Usage.project_id == p.id)).all()
    assert len(use) == 3 and use[0].model == model and (use[0].input_tokens, use[0].cached_tokens) == (5000, 4000)
    assert use[0].cost_usd == pytest.approx((9000 * 1 + 1200 * 10) / 1e6)


def test_openai_mistakes_are_explained(world):
    fake, c = world
    put = lambda **kw: c.put("/api/llm", json={"settings": {"provider": "compatible", "base_url": fake.url + "/v1", "model": "m", **kw}, "key": "k"})  # noqa: E731
    assert put(base_url="").status_code == 422 and put(model="").status_code == 422
    put(model="gpt-new")
    assert "Choose OpenAI as the provider" in c.post("/api/llm/test").json()["message"]
    put(base_url=fake.url + "/nothing")
    assert "404" in c.post("/api/llm/test").json()["message"]
    put(base_url="http://127.0.0.1:9/v1")
    assert "cannot reach" in c.post("/api/llm/test").json()["message"]


def test_strict_schema_is_closed():
    def walk(x):
        if isinstance(x, dict):
            if "properties" in x:
                assert x["additionalProperties"] is False and x["required"] == list(x["properties"])
            assert "enum" not in x or "type" in x
            for v in x.values():
                walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    for m in (Review, Verdicts, Pages):
        walk(strict_schema(m))
    assert "title" in strict_schema(Review)["$defs"]["AIFinding"]["properties"]  # a field of that name stays
    assert find_json('Here:\n```json\n{"a": 1}\n```') == '{"a": 1}'
