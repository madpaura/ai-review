"""How comments and summaries read, and what the team's agreement teaches."""
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from ai_review import chat, learn, prompts, render
from ai_review.db import FindingRow, Learning, Project, PullRequest, Run, session
from ai_review.providers import Event, Message
from ai_review.providers.bitbucket_cloud import BitbucketCloud
from ai_review.providers.bitbucket_dc import BitbucketDC
from ai_review.providers.github import GitHub
from ai_review.schema import Comments, ProjectSettings

LONG = "**The length check was removed**\n\n" + "A long name overflows the buffer. " * 12


def finding(**k):
    return {"severity": "high", "category": "memory", "tool": "ai", "rule": "", "message": LONG, "fix": "", "suggestion": None, "path": "a.c", "line": 3, "posted": True} | k


@pytest.mark.parametrize("message,fix", [
    (LONG, ""), ("word " * 300, ""), ("`x` and " * 100, "Do this. " * 50), ("See [the page](https://example.com/" + "a" * 400 + "). " * 9, "")])
def test_a_comment_fits_in_two_lines_and_keeps_its_code(message, fix):
    code = "```c\nif (n >= MAX)\n    return -1;\n```"
    text, *rest = render.inline(finding(message=message, fix=f"{fix}\n\n{code}"), Comments()).split("\n\n")
    assert render.seen(text) <= 2 * render.WIDTH and "\n" not in text and text.count("`") % 2 == 0
    assert rest == [code]


def test_comment_settings():
    code = "```\nx = 1;\n```"
    assert render.inline(finding(), Comments(lines=0)).count("overflows") == 12
    assert "```" not in render.inline(finding(fix=code), Comments(code=False))
    assert "```" not in render.inline(finding(fix=code, suggestion="x = 1;"), Comments())  # the host shows the suggestion
    assert render.inline(finding(tool="cppcheck", message="Null pointer.", fix="Check `p` first."), Comments()) == "🔴 **High:** Null pointer. Check `p` first. (cppcheck)"
    lead = finding(tool="races", message="shared data.", fix=f"Lock it:\n\n{code}")
    assert render.inline(lead, Comments()) == f"🔴 **High:** Shared data. Lock it (races):\n\n{code}"
    said = prompts.system(ProjectSettings().prompts, "review", Comments(lines=1, tone="teaching"))
    assert "fit in 1 lines" in said and prompts.TONE["teaching"] in said and said.endswith(prompts.FIXED["review"])


def test_summary_parts_can_be_switched_off():
    data = {"summary": "It changes the parser. " * 40, "risk": "high", "risk_reason": "Outside input.", "review_minutes": 5, "reviewers": ["kim"], "walkthrough": [{"path": "a.c", "change": "x"}], "questions": ["Why?"],
            "requirements": [{"item": "Short names", "status": "met", "note": ""}, {"item": "Reject", "status": "missing", "note": "No check."}], "diff_coverage": 80}
    cfg = ProjectSettings()
    text = render.summary(1, data, [finding(severity="low", posted=False)], "pass", cfg, True, "abc")
    assert "1 of 2 met" in text and "Short names" not in text and "Walkthrough" not in text and "**Reviewers:** kim" in text and text.count("It changes") < 12
    off = ProjectSettings(comments={k: False for k, f in Comments.model_fields.items() if f.annotation is bool})
    bare = render.summary(1, data, [finding(severity="low", posted=False)], "pass", off, True, "abc")
    assert not any(w in bare for w in ("Risk", "Requirements", "Questions", "Coverage", "a.c")) and "1 more finding is in the report" in bare


@pytest.mark.parametrize("text,yes", [("Agreed", 1), ("👍🏽", 1), ("Good catch, will fix it!", 1), ("yes, agreed. Thanks", 1), ("+1", 1), ("not agreed", 0), ("agreed, but why?", 0), ("thanks", 0), ("makes sense to you maybe", 0)])
def test_what_counts_as_agreement(text, yes):
    assert learn.agrees(text) == bool(yes)


@pytest.fixture
def thread(monkeypatch):
    """A finding with a comment, and a function that answers in its thread."""
    with session() as s:
        p = Project(slug=f"talk-{id(monkeypatch)}", name="Talk", provider="github", repo="a/b", settings={}, secrets="")
        s.add(p); s.flush()
        pr = PullRequest(project_id=p.id, number=1); s.add(pr); s.flush()
        run = Run(project_id=p.id, pr_id=pr.id, head_sha="abc"); s.add(run); s.flush()
        f = FindingRow(run_id=run.id, pr_id=pr.id, project_id=p.id, fingerprint="f", tool="ai", rule="", category="memory", severity="high", message=LONG, comment_id="7")
        s.add(f); s.flush()
        pid, fid, row = p.id, f.id, pr
    box = SimpleNamespace(pid=pid, fid=fid, said=[], ours=1, cfg=ProjectSettings(), likes={}, asked=[])
    host = SimpleNamespace(get_pr=lambda n: None, reply=lambda ev, t: box.said.append(t), thread=lambda ev: [Message("bot", "x", True)] * box.ours, likes=lambda n, ids, team: box.likes)
    monkeypatch.setattr(chat, "open_project", lambda _: (None, box.cfg, {}, host))
    monkeypatch.setattr(chat, "upsert_pr", lambda *_: row)
    monkeypatch.setattr(chat, "converse", lambda text, *_: box.asked.append(text) or "an answer")
    box.say = lambda text, root="7": chat.handle(pid, vars(Event("comment", 1, author="kim", trusted=True, text=text, comment_id="9", root_id=root, inline=True)))
    box.host, box.pr = host, row.id
    box.known = lambda: known(pid)
    yield box
    with session() as s:
        s.delete(s.get(Project, pid))


def known(pid):
    with session() as s:
        return [(x.kind, x.author, x.text) for x in s.scalars(select(Learning).where(Learning.project_id == pid))]


def test_agreeing_is_kept_once_and_dismissing_takes_it_back(thread):
    thread.say("Good catch, thanks!"); thread.say("agree")
    [(kind, who, text)] = thread.known()
    assert (kind, who) == ("agreed", "kim") and text.startswith("[memory] The length check was removed.") and len(text) < 450
    assert not thread.asked and "noted" in thread.said[0]
    thread.say("dismiss")
    assert thread.known() == []


def test_a_question_is_not_an_agreement(thread):
    thread.say("agreed, but is it reachable?"); thread.say("agree that it isn't reachable")
    thread.ours = 2
    thread.say("makes sense")  # answers our last reply, not the finding
    assert len(thread.asked) == 3 and not thread.known()


def test_help_without_the_name(thread):
    thread.say("@help", root="")
    assert "`dismiss <reason>`" in thread.said[-1] and "`@ai-review pause`" in thread.said[-1]
    thread.say("ask @help about it", root="")
    assert len(thread.said) == 1


def test_likes_are_read_once_and_can_be_off(thread):
    thread.likes = {"7": ["lee"], "8": ["lee"]}
    off = ProjectSettings(comments={"learn": False})
    assert learn.collect(thread.pid, off, thread.host, thread.pr, 1) == 0
    assert learn.collect(thread.pid, thread.cfg, thread.host, thread.pr, 1) == 1
    assert learn.collect(thread.pid, thread.cfg, thread.host, thread.pr, 1) == 0
    thread.host.likes = None  # a broken host must not stop a review
    with session() as s:
        s.get(FindingRow, thread.fid).agreed_by = ""
    assert learn.collect(thread.pid, thread.cfg, thread.host, thread.pr, 1) == 0


def test_hosts_report_likes_of_team_members_only(monkeypatch):
    up = lambda who, what="+1", **k: {"content": what, "user": {"login": who, **k}}  # noqa: E731
    asked = []

    def github(private):
        def call(self, method, path, ok_missing=False, **_):
            asked.append(path.split("?")[0])
            if path.startswith("/repos/a/b/pulls/1/comments"):
                return [{"id": 7, "reactions": {"+1": 2}}, {"id": 8, "reactions": {"+1": 0, "-1": 3}}, {"id": 99, "reactions": {"+1": 1}}]
            if "/reactions" in path:
                return [up("kim", "-1"), up("stranger"), up("bot", type="Bot"), up("lee"), up("max")]
            if "/collaborators/" in path:
                return {} if path.endswith("lee") else None
            return {"private": private}
        return call
    monkeypatch.setattr(GitHub, "call", github(True))
    assert GitHub("a/b", {}).likes(1, ["7", "8"], set()) == {"7": ["stranger", "lee", "max"]}
    assert "/repos/a/b/pulls/comments/8/reactions" not in asked and "/repos/a/b/pulls/comments/99/reactions" not in asked
    monkeypatch.setattr(GitHub, "call", github(False))
    assert GitHub("a/b", {}).likes(1, ["7"], {"max"}) == {"7": ["lee", "max"]}

    for public, want in ((False, {"7": ["Kim", "lee"]}), (True, {"7": ["Kim"]})):
        monkeypatch.setattr(BitbucketDC, "call", lambda self, m, p, ok_missing=False, public=public, **_: ({"values": [{"name": "Kim"}, {"name": "lee"}]} if "/comments/7/" in p else None) if "comment-likes" in p
                            else {"toRef": {"repository": {"public": public}}})
        assert BitbucketDC("P/r", {}, "http://x").likes(1, ["7", "8"], {"kim"}) == want
    assert BitbucketCloud("a/b", {}).likes(1, ["7"], set()) == {}
