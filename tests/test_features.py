"""The features a team turns on or off: group settings, silent mode, the note after a push, descriptions, and noise control."""
import json

from sqlalchemy import select
from test_flow import GH_PR, add, drain, hook, world  # noqa: F401
from test_groups import c, project  # noqa: F401

from ai_review import learn, pipeline, render
from ai_review.db import FindingRow, Learning, PullRequest, Run, now, session
from ai_review.providers.bitbucket_cloud import BitbucketCloud
from ai_review.providers.bitbucket_dc import BitbucketDC

# ---- group settings --------------------------------------------------------------------------

def test_projects_follow_their_group_until_they_say_otherwise(c):  # noqa: F811
    g = c.post("/api/groups", json={"name": "Team"}).json()["id"]
    a, b = project(c, "A", group_id=g), project(c, "B", group_id=g, settings={"gate": {"fail_on": "critical"}})
    get = lambda p: c.get(f"/api/projects/{p['id']}").json()  # noqa: E731
    r = c.patch(f"/api/groups/{g}/settings", json={"settings": {"gate": {"fail_on": "medium"}, "comments": {"lines": 3}, "monthly_budget_usd": 20, "review": {"drafts": False}}})
    assert r.status_code == 200 and r.json()["own"] == ["comments.lines", "gate.fail_on", "monthly_budget_usd"]  # drafts is the built-in value
    assert get(a)["settings"]["gate"]["fail_on"] == "medium" and get(b)["settings"]["gate"]["fail_on"] == "critical"
    assert get(b)["settings"]["comments"]["lines"] == 3 and get(b)["settings"]["monthly_budget_usd"] == 20
    assert pipeline.open_project(a["id"])[1].gate.fail_on == "medium"  # what a review uses

    # A page saves all its fields. Those that match the group keep following it.
    page = get(a)["settings"]["comments"]
    c.patch(f"/api/projects/{a['id']}", json={"settings": {"comments": {**page, "tone": "direct"}}})
    assert get(a)["own"] == ["comments.tone"]
    c.patch(f"/api/groups/{g}/settings", json={"settings": {"comments": {"lines": 4}}})
    assert (get(a)["settings"]["comments"]["lines"], get(a)["settings"]["comments"]["tone"]) == (4, "direct")

    # A project can choose the built-in value although its group differs, and go back.
    c.patch(f"/api/projects/{a['id']}", json={"settings": {"comments": {"lines": 2}}})
    assert get(a)["settings"]["comments"]["lines"] == 2 and get(a)["from_group"]["comments.lines"] == 4
    c.patch(f"/api/projects/{a['id']}", json={"settings": {"comments": {"lines": 4}}})
    assert get(a)["own"] == ["comments.tone"]

    # The switch, and leaving the group or losing it.
    c.patch(f"/api/projects/{a['id']}", json={"settings": {"features": {"group_settings": False}}})
    assert get(a)["settings"]["comments"]["lines"] == 2 and get(a)["from_group"] == {}
    c.patch(f"/api/projects/{a['id']}", json={"settings": {"features": {"group_settings": True}}})
    c.patch(f"/api/projects/{a['id']}", json={"group_id": None})
    assert get(a)["settings"]["comments"]["lines"] == 4 and get(a)["settings"]["gate"]["fail_on"] == "medium"
    c.delete(f"/api/groups/{g}")
    assert get(b)["settings"]["monthly_budget_usd"] == 20 and get(b)["settings"]["gate"]["fail_on"] == "critical"


def test_a_group_cannot_set_what_belongs_to_one_repository(c):  # noqa: F811
    g = c.post("/api/groups", json={"name": "Team"}).json()["id"]
    for bad in ({"api_url": "https://x.example"}, {"knowledge": {"jira_url": "https://x.example"}}, {"features": {"group_settings": False}}, {"gate": {"fail_on": "nope"}}, {"nope": {"x": 1}}):
        assert c.patch(f"/api/groups/{g}/settings", json={"settings": bad}).status_code == 422, bad
    assert c.get(f"/api/groups/{g}/settings").json()["own"] == []


# ---- silent mode, the note after a push, descriptions ----------------------------------------

def push(c, p, repo, action="synchronize"):  # noqa: F811
    hook(c, p, {"X-GitHub-Event": "pull_request"}, {**GH_PR, "action": action}); drain()
    return c.get(f"/api/runs?project={p['id']}").json()["runs"][0]


def test_silent_then_trusted_then_described(world):  # noqa: F811
    fake, repo, c = world  # noqa: F811
    p = add(c, fake, "github", build={}, embedded={}, features={"silent": True, "describe": True})
    first = push(c, p, repo, "opened")
    assert first["status"] == "done" and not fake.calls and not fake.statuses
    seen = c.get(f"/api/runs/{first['id']}").json()
    assert seen["findings"] and seen["summary"]["silent"]
    assert hook(c, p, {"X-GitHub-Event": "issue_comment"}, {"action": "created", "issue": {"number": 1, "pull_request": {}}, "comment": {"id": 5, "body": "@help", "user": {"login": "kim"}, "author_association": "MEMBER"}}).status_code == 200
    drain()
    assert not fake.calls

    # Trusted: the same findings are posted now. Nobody saw the silent review, so there is nothing to compare with.
    c.patch(f"/api/projects/{p['id']}", json={"settings": {"features": {"silent": False}}})
    c.post(f"/api/projects/{p['id']}/review", json={"number": 1}); drain()
    assert sum(k == "inline" for k, _ in fake.calls) > 3 and fake.statuses == ["pending", "failure"]
    text = [x["body"] for k, x in fake.calls if k == "summary"][-1]
    assert "Since the last review" not in text
    assert fake.pr["title"] == "FW-7 Smooth the sensor input"  # keeps the ticket
    assert fake.pr["body"].startswith("Moving average.\n\n---\n" + render.OURS) and "Averages 64 samples" in fake.pr["body"] and "@everyone" not in fake.pr["body"]

    # The next review sees only the author's words, writes nothing new, and says what changed.
    n = len(fake.prompts)
    c.post(f"/api/projects/{p['id']}/review", json={"number": 1}); drain()
    asked = json.dumps([q["messages"][0]["content"] for q in fake.prompts[n:]])
    assert "Moving average." in asked and "Averages 64 samples" not in asked
    assert sum(k == "describe" for k, _ in fake.calls) == 1
    text = [x["body"] for k, x in fake.calls if k == "edit"][-1]
    assert "**Since the last review**" in text and "0 fixed, 0 new," in text
    c.patch(f"/api/projects/{p['id']}", json={"settings": {"features": {"since_last": False}}})
    c.post(f"/api/projects/{p['id']}/review", json={"number": 1}); drain()
    assert "Since the last review" not in [x["body"] for k, x in fake.calls if k == "edit"][-1]


def test_texts():
    ours = render.with_description("Mine.\r\n\r\nMore.", "First")
    assert render.own_words(ours) == "Mine.\n\nMore." and render.with_description(ours, "Second") == ours.replace("First", "Second")
    assert render.with_description("", "Only ours").startswith(render.OURS) and render.own_words(render.with_description("", "x")) == ""
    assert render.title("Add a filter.", "wip FW-7 and AB-12") == "FW-7 AB-12 Add a filter" and render.title("Fix FW-7", "FW-7") == "Fix FW-7" and render.title(" ", "old") == "old"
    assert render.since({"sha": "abc", "fixed": 3, "new": ["a.c:1", "", "b.c:2", "c.c:3", "d.c:4"], "open": 4}) == "**Since the last review** (`abc`): 3 fixed, 5 new, 4 still open. New: `a.c:1`, `b.c:2` and 2 more."


def test_an_edit_on_bitbucket_keeps_the_reviewers(monkeypatch):
    sent = []
    for cls, pr in ((BitbucketCloud, {"reviewers": [{"uuid": "{1}", "nickname": "kim"}]}), (BitbucketDC, {"version": 4, "reviewers": [{"user": {"name": "kim"}, "approved": True}]})):
        monkeypatch.setattr(cls, "call", lambda self, method, path, pr=pr, **k: sent.append(k["json"]) if method == "PUT" else pr)
        cls("a/b", {}, "http://x").describe(1, "T", "B")
    assert sent == [{"title": "T", "description": "B", "reviewers": [{"uuid": "{1}"}]}, {"version": 4, "title": "T", "description": "B", "reviewers": [{"user": {"name": "kim"}}]}]


# ---- noise control ---------------------------------------------------------------------------

def findings(pid, rule, dismissed, fixed=0, opened=0, tool="cppcheck"):
    with session() as s:
        pr = s.scalar(select(PullRequest).where(PullRequest.project_id == pid))
        if not pr:
            s.add(pr := PullRequest(project_id=pid, number=1)); s.flush()
        s.add(r := Run(project_id=pid, pr_id=pr.id, head_sha="a", status="done", finished_at=now())); s.flush()
        for i, st in enumerate(["dismissed"] * dismissed + ["fixed"] * fixed + ["open"] * opened):
            s.add(FindingRow(run_id=r.id, pr_id=pr.id, project_id=pid, fingerprint=f"{rule}{i}", tool=tool, rule=rule, category="static", severity="low", path="a.c", line=i, message=f"{rule} here", status=st, closed_at=None if st == "open" else now()))


def test_noisy_rules_are_suggested_and_an_admin_decides(c):  # noqa: F811
    p = project(c, "N"); pid = p["id"]
    findings(pid, "loud", 5, 1, opened=2); findings(pid, "few", 4); findings(pid, "useful", 6, 3); findings(pid, "keep", 5); findings(pid, "bug", 9, tool="ai")
    get = lambda: c.get(f"/api/projects/{pid}/noise").json()  # noqa: E731
    assert {x["rule"]: (x["dismissed"], x["decided"]) for x in get()["rules"]} == {"cppcheck/loud": (5, 6), "cppcheck/keep": (5, 5)}
    assert c.post(f"/api/projects/{pid}/noise", json={"rule": "cppcheck/useful", "silence": True}).status_code == 409
    c.post(f"/api/projects/{pid}/noise", json={"rule": "cppcheck/loud", "silence": True})
    c.post(f"/api/projects/{pid}/noise", json={"rule": "cppcheck/keep", "silence": False})
    assert get()["rules"] == []
    with session() as s:
        assert s.scalar(select(Learning.rule).where(Learning.project_id == pid)) == "cppcheck/loud"
        assert set(s.scalars(select(FindingRow.status).where(FindingRow.project_id == pid, FindingRow.rule == "loud"))) == {"dismissed", "fixed", "silenced"}  # not called fixed later
    with session() as s:
        for f in s.scalars(select(FindingRow).where(FindingRow.project_id == pid, FindingRow.rule == "keep")):
            f.closed_at = now()
    assert [x["rule"] for x in get()["rules"]] == ["cppcheck/keep"]  # dismissed again after that
    c.patch(f"/api/projects/{pid}", json={"settings": {"features": {"noise": False}}})
    assert get() == {"on": False, "rules": []}


def test_deciding_on_noise_needs_an_admin(c):  # noqa: F811
    p = project(c, "V")
    findings(p["id"], "loud", 5)
    c.post("/api/users", json={"name": "vic", "password": "0123456789", "role": "viewer"})
    c.post("/api/login", json={"name": "vic", "password": "0123456789"})
    assert c.post(f"/api/projects/{p['id']}/noise", json={"rule": "cppcheck/loud", "silence": True}).status_code == 403
    assert len(learn.noisy(p["id"])) == 1
    c.post("/api/login", json={"name": "admin", "password": "test-password"})
