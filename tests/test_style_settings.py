"""Code style through the dashboard and a whole review: learning, the team's own style, and what the model is told."""
import json

import pytest
from fastapi.testclient import TestClient
from test_flow import GH_PR, add, drain, has_image, hook, world  # noqa: F401

from ai_review import api, pipeline, sandbox, style
from ai_review.db import FindingRow, Learning, StyleTemplate, now, session
from ai_review.schema import ProjectSettings


@pytest.fixture
def c():
    with TestClient(api.app, headers={"X-AI-Review": "1"}) as c:
        assert c.post("/api/login", json={"name": "admin", "password": "test-password"}).status_code == 200
        yield c


def new(c, **settings):
    r = c.post("/api/projects", json={"name": "Style", "provider": "github", "repo": "a/b", "settings": settings})
    assert r.status_code == 200, r.text
    return r.json()["id"]


@pytest.mark.parametrize("bad,why", [
    ({"c": {"functions": "kebab"}}, "naming style"), ({"c": {"functions": "/([/"}}, "regular expression"), ({"python": {"config": "line-length ="}}, "ruff.toml"), ({"javascript": {"config": "{"}}, "biome.json"),
    ({"rules": [{"name": "x", "pattern": "("}]}, "regular expression"), ({"c": {"indent": "5"}}, "style.c.indent")])
def test_a_wrong_style_is_refused(c, bad, why):
    r = c.patch(f"/api/projects/{new(c)}", json={"settings": {"style": bad}})
    assert r.status_code == 422 and why in r.json()["detail"]


def test_a_style_can_come_from_the_group(c):
    g = c.post("/api/groups", json={"name": "Style team"}).json()["id"]
    pid = new(c)
    c.patch(f"/api/groups/{g}/settings", json={"settings": {"style": {"c": {"functions": "g_{snake_case}"}, "words": "No magic numbers."}}})
    p = c.patch(f"/api/projects/{pid}", json={"group_id": g}).json()
    assert p["settings"]["style"]["c"]["functions"] == "g_{snake_case}" and "style.c" in p["from_group"] and "style.c" not in p["own"]
    p = c.patch(f"/api/projects/{pid}", json={"settings": {"style": {"c": {"functions": "camelCase"}}}}).json()
    assert p["settings"]["style"]["c"]["functions"] == "camelCase" and p["settings"]["style"]["words"] == "No magic numbers." and "style.c" in p["own"]


def test_loose_lint_rules():
    t = StyleTemplate(data={"lint": {"ruff/SIM105": {}, "ruff/I001": {}}})
    cfg = ProjectSettings.model_validate({"style": {"lint_off": ["shellcheck/SC2*"], "lint_keep": ["ruff/I001"]}})
    got = style.loose(cfg, t)
    assert got == ["shellcheck/SC2*", "ruff/SIM105"] and style.is_loose(got, {"tool": "shellcheck", "rule": "SC2086"})
    cfg.style.from_code = False
    assert style.loose(cfg, t) == ["shellcheck/SC2*"]


def test_the_style_in_words():
    told = style.in_words({"c": {"indent": "4", "functions": "snake_case", "formatter": "learned"}, "python": {"formatter": "repository"}})
    assert told == "C: indentation 4 spaces, functions snake_case"


def test_names_are_not_taken_for_defects():
    name = {"tool": "code-style", "rule": "naming-variables", "category": "style", "severity": "low", "path": "a.c", "line": 3, "message": "Variable `leakCount` should be `leak_count`", "suggestion": None, "fix": ""}
    leak = {**name, "tool": "cppcheck", "rule": "memleak", "category": "memory", "severity": "high", "message": "Memory leak"}
    assert len(pipeline.merge([name, leak])) == 2


def test_a_failure_keeps_what_was_learned(project, monkeypatch, tmp_path):
    from ai_review.db import Project
    with session() as s:
        s.add(StyleTemplate(project_id=project, sha="abc", data={"languages": {"c": {}}}, at=now()))
        p = s.get(Project, project)
    monkeypatch.setattr(style.gitops, "export", lambda *a: (a[2]).mkdir(parents=True))
    monkeypatch.setattr(style, "recent", lambda *a: [])
    monkeypatch.setattr(sandbox, "cleanup", lambda *a: None)
    monkeypatch.setattr(sandbox, "run_phase", lambda *a: {"findings": []})  # what an older image answers
    row = style.learn(p, ProjectSettings(), tmp_path, "def")
    assert "Build it again" in row.error and row.sha == "abc" and style.template(project).data == {"languages": {"c": {}}}


@pytest.mark.skipif(not has_image, reason="needs Docker and the analyzer image")
def test_learned_then_set_by_the_team(world):  # noqa: F811
    fake, repo, c = world  # noqa: F811
    p = add(c, fake, "github", build={}, embedded={})
    drain()
    got = c.get(f"/api/projects/{p['id']}/style").json()
    assert got["job"]["state"] == "done" and not got["error"] and got["sha"] == repo["base"][:10], got
    log = [x["text"] for x in c.get(f"/api/jobs/{got['job']['id']}").json()["log"]]
    assert any("existing code" in x for x in log)

    c.patch(f"/api/projects/{p['id']}", json={"settings": {"style": {"c": {"functions": "PascalCase", "line_length": 60}, "words": "Every buffer length is a named constant.",
                                                                     "rules": [{"name": "No strcpy", "pattern": r"\bstrcpy\(", "message": "Use strlcpy."}], "lint_off": ["cppcheck/*"]}}})
    hook(c, p, {"X-GitHub-Event": "pull_request"}, GH_PR); drain()
    with session() as s:
        rows = [f for f in s.query(FindingRow).filter(FindingRow.project_id == p["id"])]
        assert not s.query(Learning).filter(Learning.project_id == p["id"]).count()
    names = [f for f in rows if f.rule == "naming-functions"]
    assert names and all(f.severity == "low" and "PascalCase" in f.message for f in names)
    assert any(f.rule == "no-strcpy" and f.message == "Use strlcpy." for f in rows)
    assert not any(f.tool == "cppcheck" and f.category == "static" for f in rows)
    run = c.get(f"/api/runs?project={p['id']}").json()["runs"][0]
    d = c.get(f"/api/runs/{run['id']}").json()
    assert {t["name"]: t["status"] for t in d["tools"]}["code-style"] == "ok"
    asked = json.dumps([q["messages"][0]["content"] for q in fake.prompts])
    assert "Every buffer length is a named constant." in asked
    assert "functions PascalCase" in asked and "This is the one exception to leaving out style" in asked
    assert any("should be" in x["body"] for k, x in fake.calls if k == "inline")
