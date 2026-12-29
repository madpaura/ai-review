import hashlib
import hmac
import json
import os
import re
from datetime import timedelta

import pytest
from sqlalchemy import select

from ai_review import extras, gitops, jobs, pipeline, render, review, sandbox, security, worker
from ai_review.db import Job, Project, Source, WikiPage, now, session
from ai_review.knowledge import graph, sources, wiki
from ai_review.knowledge.cite import Library
from ai_review.knowledge.parse import parse
from ai_review.llm import LLMUnavailable
from ai_review.providers import BitbucketCloud, BitbucketDC, GitHub
from ai_review.schema import ProjectSettings


@pytest.fixture
def project():
    with session() as s:
        p = Project(slug=os.urandom(4).hex(), name="p", provider="github", repo="a/b", settings={}, secrets="")
        s.add(p); s.flush()
        return p.id


# ---- security --------------------------------------------------------------------------------

def test_signature():
    good = "sha256=" + hmac.new(b"k", b"body", hashlib.sha256).hexdigest()
    assert security.verify_signature("k", b"body", good)
    assert not security.verify_signature("k", b"other", good)
    assert not security.verify_signature("", b"body", "sha256=" + hmac.new(b"", b"body", hashlib.sha256).hexdigest())
    assert not security.verify_signature("k", b"body", None)
    assert not security.verify_signature("k", b"body", "sha256=é")


def test_secrets_round_trip():
    sealed = security.seal({"token": "abc"})
    assert "abc" not in sealed and security.unseal(sealed) == {"token": "abc"}


def test_comments_cannot_ping_or_hide():
    out = security.clean_markdown("hi @team <!-- x --> ![a](https://evil/x.png) <img src=x> a@b.c `@decorator`")
    assert "@team" not in out and "<!--" not in out and "evil" not in out and "<img" not in out
    assert "a@b.c" in out and "`@decorator`" in out


def test_checkout_links_are_not_followed(tmp_path):
    (tmp_path / "secret").write_text("s"); root = tmp_path / "r"; root.mkdir()
    (root / "ok").write_text("fine"); (root / "link").symlink_to(tmp_path / "secret"); (root / "dir").symlink_to(tmp_path)
    assert gitops.read_file(root, "ok") == "fine"
    for bad in ("link", "dir/secret", "../secret", "missing"):
        assert gitops.read_file(root, bad) is None


def test_sandbox_result_must_be_a_file(tmp_path):
    (tmp_path / "real").write_text('{"findings": []}')
    (tmp_path / "link").symlink_to(tmp_path / "real")
    os.mkfifo(tmp_path / "pipe")
    assert sandbox.read_result(tmp_path / "real") == {"findings": []}
    for bad in ("link", "pipe", "none"):
        with pytest.raises(sandbox.SandboxError):
            sandbox.read_result(tmp_path / bad)


# ---- diffs -----------------------------------------------------------------------------------

DIFF = """diff --git a/a.c b/a.c
index 1..2 100644
--- a/a.c
+++ b/a.c
@@ -1,4 +1,5 @@ int x;
 one
--- a sql comment that was removed
+++ i; looks like a header
+two
 three
 four
\\ No newline at end of file
diff --git a/old name.py b/new name.py
similarity index 90%
rename from old name.py
rename to new name.py
@@ -5 +5 @@
-a
+b
diff --git a/x.bin b/x.bin
new file mode 100644
Binary files /dev/null and b/x.bin differ
"""


def test_parse_diff():
    a, b, c = gitops.parse_diff(DIFF)
    assert (a.path, a.added, a.removed) == ("a.c", [2, 3], 1) and a.ranges == [[2, 3]]
    assert "     3 +two" in a.text
    assert (b.path, b.old_path, b.status, b.added) == ("new name.py", "old name.py", "renamed", [5])
    assert (c.path, c.status) == ("x.bin", "added") or c.status == "binary"


# ---- hosts -----------------------------------------------------------------------------------

def test_github_events():
    pr = {"number": 3, "merged": True, "user": {"login": "sam"}, "author_association": "MEMBER"}
    e = GitHub.parse({"x-github-event": "pull_request"}, {"action": "closed", "pull_request": pr})
    assert (e.kind, e.number, e.merged) == ("closed", 3, True)
    assert GitHub.parse({"x-github-event": "pull_request"}, {"action": "labeled", "pull_request": pr}) is None
    c = {"id": 8, "in_reply_to_id": 5, "body": "why?", "user": {"login": "eve"}, "author_association": "NONE"}
    e = GitHub.parse({"x-github-event": "pull_request_review_comment"}, {"action": "created", "comment": c, "pull_request": pr})
    assert (e.root_id, e.comment_id, e.trusted) == ("5", "8", False)
    assert GitHub.parse({"x-github-event": "issue_comment"}, {"action": "created", "comment": c, "issue": {"number": 1}}) is None


def test_bitbucket_events():
    body = {"actor": {"nickname": "sam"}, "repository": {"is_private": True}, "pullrequest": {"id": 4},
            "comment": {"id": 9, "content": {"raw": "hi"}, "parent": {"id": 7}, "inline": {"path": "a", "to": 1}}}
    e = BitbucketCloud.parse({"x-event-key": "pullrequest:comment_created"}, body)
    assert (e.kind, e.number, e.root_id, e.inline, e.trusted) == ("comment", 4, "7", True, True)
    assert BitbucketCloud.parse({"x-event-key": "pullrequest:fulfilled"}, body).merged
    dc = {"actor": {"name": "sam"}, "pullRequest": {"id": 4, "toRef": {"repository": {"public": True}}}, "comment": {"id": 9, "text": "hi"}, "commentParentId": 7}
    e = BitbucketDC.parse({"x-event-key": "pr:comment:added"}, dc)
    assert (e.root_id, e.trusted) == ("7", False)
    assert BitbucketDC.parse({"x-event-key": "pr:from_ref_updated"}, dc).kind == "updated"


# ---- the graph -------------------------------------------------------------------------------

def test_parse_languages():
    names = lambda path, src: {(n.kind, n.name) for n in parse(path, src)[1:]}  # noqa: E731
    assert names("a.c", "static int *f(int a) { return g(a); }\nstruct S { int x; };\n#define M(x) x\n") == {("function", "f"), ("type", "S"), ("macro", "M")}
    assert names("a.cpp", "class K { void m() { n(); } };\nint K::q() { return 1; }") >= {("type", "K"), ("function", "m"), ("function", "q")}
    assert names("a.ts", "export const go = (x: number) => run(x);\ninterface Z { a: string }") == {("function", "go"), ("type", "Z")}
    assert names("A.java", "class A { int f() { return g(); } }") == {("type", "A"), ("function", "f")}
    assert parse("a.py", "def f():\n    self.g()\n")[1].refs == ["g"]


def test_index_retrieval_and_impact(project, tmp_path):
    from fakes import sh
    files = {"lib/crc.c": "int crc(int a) { return a; }\n", "lib/crc.h": "int crc(int a);\n", "app/boot.c": '#include "crc.h"\nint boot(void) { return crc(1); }\n',
             "app/ui.c": "int draw(void) { return 0; }\n"}
    for p, t in files.items():
        (tmp_path / p).parent.mkdir(exist_ok=True); (tmp_path / p).write_text(t)
    sh("git", "init", "-q", cwd=tmp_path); sh("git", "add", "-A", cwd=tmp_path); sh("git", "commit", "-qm", "1", cwd=tmp_path)
    one = sh("git", "rev-parse", "HEAD", cwd=tmp_path)
    assert graph.index(project, tmp_path, one)["files_parsed"] == 4
    t = [graph.Touched("crc", "lib/crc.c", 1, "function", "int crc(int a)", "int crc(int a, int b)")]
    g = graph.Graph(project)
    assert [n.name for n in g.relevant(t, "", {"lib/crc.c"})][0] == "boot"
    assert g.impact(t, {"lib/crc.c"})[0]["callers"] == ["app/boot.c:2 boot"]
    assert g.impact(t, {"lib/crc.c", "app/boot.c"}) == []
    (tmp_path / "app/ui.c").write_text("int draw(void) { return crc(2); }\n")
    sh("git", "commit", "-qam", "2", cwd=tmp_path)
    assert graph.index(project, tmp_path, sh("git", "rev-parse", "HEAD", cwd=tmp_path))["files_parsed"] == 1
    g = graph.Graph(project)
    assert {n.name for n in g.callers(g.by_name["crc"][0].id)} == {"boot", "draw"}


# ---- documents -------------------------------------------------------------------------------

def test_wiki_search_links_symbols_to_pages(project):
    wiki.save(project, wiki.Page(slug="A", title="Budget", body="`pid_step` must stay in ITCM", rules=[]), None)
    wiki.save(project, wiki.Page(slug="b", title="Other", body="nothing here", rules=[]), None)
    assert [p.slug for p in wiki.search(project, "zzz", {"pid_step"})] == ["a"]


class Writer:
    """Stands in for the model: returns the pages it is told to and keeps what it was shown."""
    def __init__(self, *answers):
        self.answers, self.seen, self.cfg = list(answers), [], ProjectSettings()

    def run(self, purpose, system, prompt, schema, effort):
        self.seen.append(prompt)
        a = self.answers.pop(0)
        if isinstance(a, Exception):
            raise a
        return wiki.Pages(pages=[wiki.Page(slug=s, title=s, body=b, rules=[]) for s, b in a])


def test_a_page_is_read_before_it_is_replaced(project):
    for n in range(8):
        wiki.save(project, wiki.Page(slug=f"p{n}", title="Clock", body="clock tree " * (n + 1), rules=[]), None)
    wiki.save(project, wiki.Page(slug="odd", title="Odd", body="keep me", rules=[]), None)
    sid, _ = wiki.add_source(project, sources.Doc("upload", "a.md", "Clock", "clock tree settings"))
    m = Writer([("odd", "replaced blindly")], [("odd", "keep me and more")])
    wiki.compile_source(m, sid)
    assert "keep me" not in m.seen[0] and "keep me" in m.seen[1]
    assert {p.slug: p.body for p in wiki.all_pages(project).values()}["odd"] == "keep me and more"


def test_wiki_update_reads_only_what_changed_and_waits_without_a_model(project, monkeypatch):
    doc = lambda n, text: wiki.add_source(project, sources.Doc("upload", n, n, text))  # noqa: E731
    first = Writer([("a", "one")], LLMUnavailable("the monthly budget is used up"))
    monkeypatch.setattr(worker, "LLM", lambda *_: first)
    monkeypatch.setattr(worker.pipeline, "open_project", lambda _: (None, ProjectSettings(), {}, None))
    doc("a", "alpha"), doc("b", "beta")
    with pytest.raises(LLMUnavailable):
        worker.do_wiki(project)
    assert len(wiki.waiting(project)) == 1 and [p.slug for p in wiki.all_pages(project).values()] == ["a"]  # b is not dumped in as it is

    second = Writer([("b", "two")])
    monkeypatch.setattr(worker, "LLM", lambda *_: second)
    worker.do_wiki(project)
    assert len(second.seen) == 1 and not wiki.waiting(project)
    third = Writer([("a", "one, now three")])
    monkeypatch.setattr(worker, "LLM", lambda *_: third)
    doc("a", "alpha changed"), doc("b", "beta")
    worker.do_wiki(project)
    assert len(third.seen) == 1 and "new version of a document" in third.seen[0] and 'slug="a" from-this-document=yes' in third.seen[0]


def test_wiki_schedule(project):
    def jobs_now():
        with session() as s:
            return [(j.status, j.payload) for j in s.scalars(select(Job).where(Job.project_id == project, Job.kind == "wiki").order_by(Job.id))]

    def age(days, status="done"):
        with session() as s:
            j = s.scalars(select(Job).where(Job.project_id == project, Job.kind == "wiki").order_by(Job.id.desc())).first()
            j.status, j.created_at = status, now() - timedelta(days=days)
    worker.schedule()
    assert jobs_now() == []  # the first build is a person's choice
    jobs.enqueue(project, "wiki", "wiki")
    age(6)
    worker.schedule()
    assert len(jobs_now()) == 1
    age(8)
    worker.schedule(), worker.schedule()
    assert jobs_now()[1:] == [("queued", {"sync": True})]
    age(8)
    with session() as s:
        s.get(Project, project).settings = {"knowledge": {"update": "monthly"}}
    worker.schedule()
    assert len(jobs_now()) == 2
    age(31)
    with session() as s:
        s.get(Project, project).settings = {"knowledge": {"update": "off"}}
    worker.schedule()
    assert len(jobs_now()) == 2


def test_neighbours_in_the_graph_pull_in_pages(project):
    for slug, body in (("direct", "`pid_step` budget"), ("next-door", "`control_loop` period"), ("far", "`uart_send`")):
        wiki.save(project, wiki.Page(slug=slug, title="T", body=body, rules=[]), None)
    assert [p.slug for p in wiki.search(project, "zzz", {"pid_step"}, near={"control_loop"})] == ["direct", "next-door"]


def test_every_rule_is_read_when_there_are_many(project):
    asked = []

    class Model:
        def run(self, purpose, system, prompt, schema, effort):
            ids = re.findall(r"^\[(\S+)\]", prompt, re.M)
            asked.append(ids)
            return schema(ids=[i for i in ids if i.endswith("7")] + ["ghost#1"])
    few = {"a#1": "short"}
    assert review.pick_rules(Model(), few, [], []) == few and not asked
    many = {f"p#{i}": "x" * 500 for i in range(300)}
    kept = review.pick_rules(Model(), many, [], [])
    assert len(asked) > 3 and [i for part in asked for i in part] == list(many)
    assert set(kept) == {i for i in many if i.endswith("7")}


def test_citations_link_and_unknown_ones_go(project):
    with session() as s:
        s.add(src := Source(project_id=project, kind="confluence", external_id="1", title="Timing [v2]", url="https://x.example/a (b)", text="t", digest="d"))
        s.flush()
        s.add(WikiPage(project_id=project, slug="timing", title="Timing", body="b", rules=["pid_step takes at most 40 us", "", "no malloc in ISRs"], source_ids=[src.id]))
    lib = Library(project, list(wiki.all_pages(project).values()), [("FW-7 Filter", "text", "https://j.example/browse/FW-7")])
    assert list(lib.rules) == ["timing#1", "timing#3"]
    text = lib.basis(["[timing#3]", "timing", "fw-7", "nope"])
    assert "rule \u201cno malloc in ISRs\u201d (from [Timing v2](https://x.example/a%20%28b%29))" in text and "[FW-7 Filter](https://j.example/browse/FW-7)" in text
    assert text.count("[Timing](") == 1 and lib.basis(["nope"]) == ""


def test_locked_page_is_kept(project):
    from ai_review.db import WikiPage
    with session() as s:
        s.add(WikiPage(project_id=project, slug="x", title="T", body="mine", locked=True, rules=[], source_ids=[]))
    assert not wiki.save(project, wiki.Page(slug="x", title="T", body="model", rules=[]), None)


def test_html_and_unknown_files():
    text = sources.html_text("<h2>Limits</h2><ul><li>ITCM 64K</li></ul><script>x</script>")
    assert "## Limits" in text and "- ITCM 64K" in text and "x" not in text.split()
    with pytest.raises(ValueError):
        sources.read_upload("a.exe", b"MZ")


# ---- whole-change checks ---------------------------------------------------------------------

def test_lock_files():
    lock = json.dumps({"packages": {"": {}, "node_modules/a": {"version": "1.0"}, "node_modules/x/node_modules/@s/b": {"version": "2.0"}}}, indent=1)
    assert {k[1:] for k in extras.packages("package-lock.json", lock)} == {("a", "1.0"), ("@s/b", "2.0")}
    assert extras.packages("requirements-dev.txt", "Foo==1.2 ; x\n# c\nbar>=2\n") == {("PyPI", "foo", "1.2"): 1}
    assert ("crates.io", "z", "3") in extras.packages("Cargo.lock", '[[package]]\nname = "z"\nversion = "3"\n')


def test_owner_patterns():
    assert extras.owner_match("*", "a/b.c") and extras.owner_match("*.c", "a/b.c") and extras.owner_match("/drivers/", "drivers/x/y.c")
    assert not extras.owner_match("/drivers/", "src/drivers/x.c") and not extras.owner_match("*.h", "a/b.c")


def test_same_defect_from_two_tools_is_one_finding():
    f = lambda tool, rule, msg, sev: extras.finding(tool, rule, "memory", sev, msg, "a.c", 5)  # noqa: E731
    out = pipeline.merge([f("cppcheck", "memleak", "Memory leak: p", "high"), f("clang-tidy", "unix.Malloc", "Potential leak of memory", "high"), f("lizard", "complexity", "x", "low")])
    assert len(out) == 2 and out[0]["also"] == ["clang-tidy"]


def test_ignore_globs():
    assert pipeline.ignored("vendor/a.c", "**/vendor/**") and pipeline.ignored("x/vendor/a.c", "**/vendor/**") and pipeline.ignored("package-lock.json", "**/package-lock.json")
    assert not pipeline.ignored("src/a.c", "**/vendor/**")


def test_firmware_patterns_are_checked():
    ProjectSettings.model_validate({"firmware": {"interrupt_handlers": ["^nand_.*_cb$"]}})
    with pytest.raises(ValueError, match="not a valid regular expression"):
        ProjectSettings.model_validate({"firmware": {"interrupt_handlers": ["nand_("]}})


def test_embedded_paths_stay_in_the_repository():
    with pytest.raises(ValueError):
        ProjectSettings.model_validate({"embedded": {"elf": "../../etc/passwd"}})


def test_summary_escapes_tables():
    assert render.cell("a|b\nc") == "a\\|b c"


# ---- the queue -------------------------------------------------------------------------------

def test_queue_replaces_waiting_and_serialises_running(project):
    with session() as s:
        s.query(Job).delete()
    a = jobs.enqueue(project, "review", "pr-1", {"number": 1, "forced": True})
    assert jobs.enqueue(project, "review", "pr-1", {"number": 1}) == a
    first = jobs.claim()
    assert first.id == a and first.payload["forced"]
    b = jobs.enqueue(project, "review", "pr-1", {"number": 1})
    assert b != a and jobs.claim() is None  # the same pull request is still running
    c = jobs.enqueue(project, "review", "pr-2", {"number": 2})
    assert jobs.claim().id == c


def test_failed_job_is_retried_but_chat_is_not(project):
    with session() as s:
        s.query(Job).delete()

    def boom(*_, **__):
        raise RuntimeError("no")
    for kind, want in (("review", "queued"), ("chat", "failed")):
        j = jobs.enqueue(project, kind)
        jobs.run_one({kind: boom})
        with session() as s:
            assert s.get(Job, j).status == want
