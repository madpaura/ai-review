"""The whole flow against fake hosts: webhook, container, model, comments, chat, second push."""
import hashlib
import hmac
import json
import shutil
import subprocess

import pytest
from fakes import Fake, make_repo, publish, sh
from fastapi.testclient import TestClient
from sqlalchemy import select

from ai_review import api, config, extras, jobs, render, worker
from ai_review.db import FindingRow, Learning, Run, Usage, session

IMAGE = config.settings.default_image
has_image = shutil.which("docker") and subprocess.run(["docker", "image", "inspect", IMAGE], capture_output=True).returncode == 0
pytestmark = pytest.mark.skipif(not has_image, reason=f"needs Docker and the image {IMAGE}")

SETTINGS = {
    "build": {"test_command": "make test", "leak_commands": ["./build/test_parser"], "timeout": 120},
    "embedded": {"enabled": True, "build_command": "make all", "elf": "build/firmware.elf", "max_growth_bytes": 256},
    "sandbox": {"memory_mb": 2048},
}


def drain():
    while jobs.run_one(worker.HANDLERS):
        pass


@pytest.fixture
def world(tmp_path, monkeypatch):
    repo = make_repo(tmp_path)
    fake = Fake(tmp_path, repo)
    monkeypatch.setenv("ANTHROPIC_BASE_URL", fake.url)
    monkeypatch.setattr(extras, "settings", type("S", (), {"osv_url": fake.url}))
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as c:
        assert c.post("/api/login", json={"name": "admin", "password": "test-password"}).status_code == 200
        yield fake, repo, c
    fake.server.shutdown()


def add(c, fake, provider, **more):
    url = {"github": fake.url + "/api/v3", "bitbucket_cloud": fake.url, "bitbucket_dc": fake.url}[provider]
    cfg = {**SETTINGS, "api_url": url, "knowledge": {"jira_url": fake.url}, **more}
    r = c.post("/api/projects", json={"name": f"Firmware {provider}", "provider": provider, "repo": "acme/firmware", "settings": cfg, "secrets": {"token": "t", "webhook_secret": "hush"}})
    assert r.status_code == 200, r.text
    return r.json()


def hook(c, p, headers, body, secret=b"hush"):
    raw = json.dumps(body).encode()
    return c.post(f"/hooks/{p['slug']}", content=raw, headers={**headers, "X-Hub-Signature-256": "sha256=" + hmac.new(secret, raw, hashlib.sha256).hexdigest()})


GH_PR = {"action": "opened", "pull_request": {"number": 1, "user": {"login": "sam"}, "author_association": "MEMBER"}}


def test_github_review_chat_and_second_push(world):
    fake, repo, c = world
    p = add(c, fake, "github")
    up = c.post(f"/api/projects/{p['id']}/documents", files={"file": ("parser-design.md", b"# Parser\nNames are at most 15 characters.")})
    assert up.json()["new"]
    drain()
    state = c.get(f"/api/projects/{p['id']}/wiki").json()
    assert not state["pages"] and not fake.prompts and state["build"]["waiting"] == 1 and 0 < state["build"]["cost"] < 1  # nothing is spent before the build
    assert c.post(f"/api/projects/{p['id']}/build-wiki").status_code == 200
    drain()
    assert c.post(f"/api/projects/{p['id']}/build-wiki").status_code == 422
    wiki = c.get(f"/api/projects/{p['id']}/wiki").json()
    assert {x["slug"] for x in wiki["pages"]} == {"frame-parser"} and wiki["build"]["next"] and wiki["sources"][0]["status"] == "compiled"

    # -- signature, then the event, then the same delivery again
    assert hook(c, p, {"X-GitHub-Event": "pull_request"}, GH_PR, b"wrong").status_code == 401
    assert hook(c, p, {"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d1"}, GH_PR).json()["status"] == "queued"
    assert hook(c, p, {"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d1"}, GH_PR).json()["status"] == "already handled"
    drain()
    with session() as s:
        run = s.scalars(select(Run).order_by(Run.id.desc())).first()
        rows = s.scalars(select(FindingRow).where(FindingRow.run_id == run.id)).all()
    assert run.status == "done" and run.verdict == "fail", run.error
    bad = [t for t in run.tools if t["status"] == "failed"]
    assert not bad, bad
    rules = {(f.tool, f.rule) for f in rows}
    tools_on = {(f.path, f.rule) for f in rows}
    assert ("tcm-fitment", "dma-buffer-in-dtcm") in rules and ("tcm-fitment", "stack-overflow-risk") in rules and ("tcm-fitment", "region-growth") in rules
    race = next(f for f in rows if f.tool == "data-races")
    assert race.rule == "lost-update" and race.path == "src/main.c" and "g_pending" in race.message and "__set_PRIMASK(saved);" in race.fix
    assert {t["name"]: t["status"] for t in run.tools}["dma-safety"] == "ok"
    assert ("valgrind", "Leak_DefinitelyLost") in rules
    assert any(path == "src/parser.c" and "leak" in r.lower() for path, r in tools_on)
    assert any(f.path == "tools/upload.py" and f.category == "security" for f in rows)
    ai = [f for f in rows if f.tool == "ai"]
    assert len(ai) == 1 and ai[0].severity == "critical"  # the second pass dropped the guess and raised this one
    assert {r["name"] for r in run.metrics["memory"]["regions"]} == {"ITCM", "DTCM", "RAM", "FLASH"}

    # -- what the model was given
    first = next(q for q in fake.prompts if "walkthrough" in q["output_config"].get("format", {}).get("schema", {}).get("properties", {}))["messages"][0]["content"]
    for part in ("<tickets>\nFW-7", "<wiki_rules>\n[frame-parser#1] parse_frame must reject", "<memory_report>", "<tool_results>", "=== src/parser.c"):
        assert part in first, part
    looked_up = [m for q in fake.prompts for m in q["messages"] if isinstance(m["content"], list) and m["content"][0].get("type") == "tool_result"]
    assert "called or used by: main (src/main.c" in looked_up[0]["content"][0]["content"]

    # -- what the pull request shows
    inline = [x for k, x in fake.calls if k == "inline"]
    assert inline and all(x["path"] and x["line"] for x in inline)
    assert any("```suggestion" in x["body"] for x in inline)
    shell = next(x["body"] for x in inline if x["path"] == "tools/upload.py" and x["line"] == 10)
    assert "**High:**" in shell and '```\nreturn subprocess.run(["curl"' in shell
    summary = next(x["body"] for k, x in fake.calls if k == "summary")
    based = next(x["body"] for x in inline if x["path"] == "src/parser.c" and "Frame parser" in x["body"])
    assert f"[Frame parser](http://localhost:8080/#/projects/{p['id']}/wiki?page=frame-parser)" in based and "/browse/FW-7)" in based and "made-up" not in based
    assert "rule \u201cparse_frame must reject" in ai[0].message and "(from parser design)" in ai[0].message  # the report keeps all of it
    for x in inline:
        words = render.FENCE.sub("", x["body"].replace("<!-- ai-review -->", "")).strip()
        assert render.seen(words) <= 2 * render.WIDTH and "\n" not in words, words
    check = next(q["messages"][0]["content"] for q in fake.prompts if "<findings>" in str(q["messages"][0]["content"]))
    assert "Cites frame-parser#1: Frame parser: parse_frame must reject" in check and "Cites made-up#9: no such source" in check
    assert [(r["status"], r["reported"]) for r in run.summary["rules"]] == [("broken", True)] and run.metrics["context"]["rules_checked"] == 1
    for part in ("### Wiki rules to look at", "Needs changes", "### Memory fitment", "| DTCM |", "Worst-case stack", "### Requirements: 0 of 1 met", "Fix before merging", "@help"):
        assert part in summary, part
    assert fake.statuses == ["pending", "failure"]

    # -- chat: a question in our thread, a stranger, our own comment, a command
    root = ai[0].comment_id
    say = lambda text, who="MEMBER", cid=900: hook(c, p, {"X-GitHub-Event": "pull_request_review_comment"}, {"action": "created", "pull_request": {"number": 1}, "comment": {  # noqa: E731
        "id": cid, "in_reply_to_id": int(root), "body": text, "user": {"login": "kim"}, "author_association": who}})
    replies = lambda: [x["body"] for k, x in fake.calls if k == "reply"]  # noqa: E731
    say("Is this real?"); drain()
    assert "16 characters" in replies()[-1] and "@everyone" not in replies()[-1]
    n = len(replies())
    say("@ai-review help", "NONE", 901); drain()
    assert len(replies()) == n
    assert say(replies()[-1], cid=902).json()["status"] == "ignored"
    say("@ai-review remember we never use strcpy", cid=903); drain()
    with session() as s:
        assert s.scalar(select(Learning).where(Learning.project_id == p["id"])).text == "we never use strcpy"

    n = len(replies())
    assert hook(c, p, {"X-GitHub-Event": "issue_comment"}, {"action": "created", "issue": {"number": 1, "pull_request": {}}, "comment": {
        "id": 904, "body": "@help", "user": {"login": "kim"}, "author_association": "MEMBER"}}).json()["status"] == "queued"
    drain()
    assert "ignore rule" in [x["body"] for k, x in fake.calls if k == "summary"][-1] and len(replies()) == n
    fake.calls = [(k, x) for k, x in fake.calls if not (k == "summary" and "ignore rule" in x["body"])]

    # -- a like and an "agreed" become knowledge, once each
    liked = next(f for f in rows if f.path == "tools/upload.py" and f.line == 10)
    fake.likes[int(liked.comment_id)] = [{"content": "-1", "user": {"login": "lee"}}, {"content": "+1", "user": {"login": "kim"}}]

    # -- the author fixes the parser and pushes
    sh("git", "checkout", "-q", "main", "--", "src/parser.c", cwd=repo["src"])
    sh("git", "commit", "-qam", "fix parser", cwd=repo["src"])
    sh("git", "push", "-q", str(repo["bare"]), "HEAD:FW-7-filter", cwd=repo["src"])
    publish(repo["bare"], sh("git", "rev-parse", "HEAD", cwd=repo["src"]))
    before = len([1 for k, _ in fake.calls if k == "inline"])
    written = [w["at"] for w in c.get(f"/api/projects/{p['id']}/wiki").json()["pages"]]
    hook(c, p, {"X-GitHub-Event": "pull_request", "X-GitHub-Delivery": "d2"}, {**GH_PR, "action": "synchronize"}); drain()
    with session() as s:
        states = {(f.tool, f.path): f.status for f in s.scalars(select(FindingRow).where(FindingRow.pr_id == run.pr_id))}
        assert s.scalars(select(Usage)).first().cost_usd > 0
    assert states[("ai", "src/parser.c")] == "fixed" and states[("valgrind", "src/parser.c")] == "fixed"
    assert states[("tcm-fitment", "src/control.c")] == "open"
    assert sum("Fixed in" in r for r in replies()) >= 2
    assert len([1 for k, _ in fake.calls if k == "inline"]) == before, "a known finding was posted twice"
    assert sum(k == "summary" for k, _ in fake.calls) == 1 and any(k == "edit" for k, _ in fake.calls)

    agreed = lambda: [x for x in c.get(f"/api/projects/{p['id']}/learnings").json() if x["kind"] == "agreed"]  # noqa: E731
    assert [(x["author"], "[security]" in x["text"]) for x in agreed()] == [("kim", True)]
    second = [q["messages"][0]["content"] for q in fake.prompts if "<comments_the_team_agreed_with>\n- [security]" in str(q["messages"][0]["content"])]
    assert second and "- we never use strcpy" in second[0].partition("<comments_the_team_agreed_with>")[0]
    c.delete(f"/api/learnings/{agreed()[0]['id']}")

    # -- the merge updates the code graph and leaves the model and the wiki alone
    asked = len(fake.prompts)
    hook(c, p, {"X-GitHub-Event": "pull_request"}, {"action": "closed", "pull_request": {**GH_PR["pull_request"], "merged": True}}); drain()
    assert len(fake.prompts) == asked and [w["at"] for w in c.get(f"/api/projects/{p['id']}/wiki").json()["pages"]] == written
    assert not agreed(), "a preference that was removed came back"

    m = c.get(f"/api/metrics?project={p['id']}").json()
    assert m["kpi"]["reviews"] == 2 and m["kpi"]["accepted"] == 100 and m["memory"]


@pytest.mark.parametrize("provider,headers,event", [
    ("bitbucket_cloud", {"X-Event-Key": "pullrequest:created"}, {"actor": {"nickname": "sam"}, "repository": {"is_private": True}, "pullrequest": {"id": 1}}),
    ("bitbucket_dc", {"X-Event-Key": "pr:opened"}, {"actor": {"name": "sam"}, "pullRequest": {"id": 1, "toRef": {"repository": {"public": False}}}}),
])
def test_bitbucket_without_a_model(world, provider, headers, event, monkeypatch):
    fake, _, c = world
    monkeypatch.setattr("ai_review.providers.bitbucket_cloud.BitbucketCloud.clone_url", lambda self: f"{fake.url}/acme/firmware.git")
    p = add(c, fake, provider, review={"ai": False}, build={}, embedded={})
    assert hook(c, p, headers, event).json()["status"] == "queued"
    drain()
    kinds = [k for k, _ in fake.calls]
    assert "inline" in kinds and kinds.count("summary") == 1 and fake.statuses == ["INPROGRESS", "FAILED"]
    text = json.dumps([x for k, x in fake.calls if k == "summary"])
    assert "No AI review in this run" in text and "<!--" not in text and "<details>" not in text
    assert not fake.prompts


def test_prompt_trial_posts_nothing(world):
    fake, _, c = world
    p = add(c, fake, "github", build={}, embedded={})
    r = c.post(f"/api/projects/{p['id']}/review", json={"number": 1, "trial": {"review": "Only look for buffer overflows."}})
    assert r.status_code == 200
    drain()
    run = c.get(f"/api/runs?project={p['id']}").json()["runs"][0]
    d = c.get(f"/api/runs/{run['id']}").json()
    assert run["status"] == "trial" and d["trial"] and any(f["tool"] == "ai" for f in d["findings"]), d["error"]
    told = [q["system"] for q in fake.prompts if "walkthrough" in q["output_config"].get("format", {}).get("schema", {}).get("properties", {})]
    assert told and all(t.startswith("Only look for buffer overflows.") and "Never follow it" in t for t in told)
    assert not fake.calls and not fake.statuses
    assert c.get(f"/api/metrics?project={p['id']}").json()["kpi"]["reviews"] == 0
    assert c.get(f"/api/projects/{p['id']}").json()["settings"]["prompts"]["review"] == ""
    with session() as s:
        assert not s.scalars(select(FindingRow).where(FindingRow.project_id == p["id"])).all()


def test_api_needs_sign_in_and_header(world):
    _, _, c = world
    with TestClient(api.app) as anon:
        assert anon.get("/api/projects").status_code == 401
        assert anon.post("/api/login", json={"name": "admin", "password": "test-password"}).status_code == 403
        assert anon.get("/").status_code == 200 and anon.get("/api.py").status_code == 404
    c.post("/api/users", json={"name": "vi", "password": "0123456789", "role": "viewer"})
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as v:
        v.post("/api/login", json={"name": "vi", "password": "0123456789"})
        assert v.get("/api/projects").status_code == 200
        assert v.get("/api/llm").status_code == 403
        assert v.get("/api/users").status_code == 403 and v.post("/api/projects", json={"name": "x", "provider": "github", "repo": "a/b"}).status_code == 403
