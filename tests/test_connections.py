"""Clone URLs, and signing in to Confluence and Jira the way each kind of server wants it."""
import httpx
import pytest
from test_groups import c, project  # noqa: F401

from ai_review import net
from ai_review.db import Pick, Project, session
from ai_review.knowledge.sources import Atlassian, SignInRefused, site_of
from ai_review.knowledge.sources import read as read_picks
from ai_review.providers.address import clone_url, read
from ai_review.providers.base import basic
from ai_review.schema import Knowledge
from ai_review.security import seal, unseal


@pytest.mark.parametrize("url,provider,repo,api,back", [
    ("https://github.com/acme/fw.git", "github", "acme/fw", "", None),
    (" github.com/acme/fw ", "github", "acme/fw", "", "https://github.com/acme/fw.git"),
    ("git@github.com:acme/fw.git", "github", "acme/fw", "", "https://github.com/acme/fw.git"),
    ("ssh://git@bitbucket.org/team/fw.git", "bitbucket_cloud", "team/fw", "", "https://bitbucket.org/team/fw.git"),
    ("https://github.com/acme/fw/pull/3", "github", "acme/fw", "", "https://github.com/acme/fw.git"),
    ("https://git.corp.example/acme/fw.git", "github", "acme/fw", "https://git.corp.example/api/v3", None),
    ("https://acme.ghe.com/acme/fw.git", "github", "acme/fw", "https://api.acme.ghe.com", None),
    ("https://kim@bitbucket.org/team/my.repo.git", "bitbucket_cloud", "team/my.repo", "", "https://bitbucket.org/team/my.repo.git"),
    ("http://bb.example:7990/scm/fw/boot.git", "bitbucket_dc", "fw/boot", "http://bb.example:7990", None),
    ("https://dev.example/bitbucket/scm/~kim/boot.git", "bitbucket_dc", "~kim/boot", "https://dev.example/bitbucket", None),
    ("https://bb.example/projects/FW/repos/boot/browse", "bitbucket_dc", "FW/boot", "https://bb.example", "https://bb.example/scm/fw/boot.git"),
    ("https://bb.example/users/kim/repos/boot", "bitbucket_dc", "~kim/boot", "https://bb.example", "https://bb.example/scm/~kim/boot.git"),
])
def test_clone_urls(url, provider, repo, api, back):
    a = read(url)
    assert (a.provider, a.repo, a.api_url) == (provider, repo, api)
    assert clone_url(a.provider, a.repo, a.api_url) == (back or url)


@pytest.mark.parametrize("url", ["", "https://github.com/acme", "ssh://git@bb.example:7999/fw/boot.git", "git@bb.example:fw/boot.git", "https://kim:secret@github.com/a/b.git",
                                 "https://gitlab.com/a/b.git", "https://bb.example/a/b/c.git", "ftp://x/a/b", "https://github.com/a b/c", "https://x:port/a/b"])
def test_clone_urls_that_cannot_work_say_why(url):
    with pytest.raises(ValueError) as e:
        read(url)
    assert "secret" not in str(e.value) and str(e.value).endswith((".", ".git", "repository.git"))


def held(pid):
    with session() as s:
        return unseal(s.get(Project, pid).secrets)


def test_a_project_needs_only_the_url_and_a_token(c):  # noqa: F811
    r = c.post("/api/projects", json={"name": "U", "clone_url": "https://bb.example/scm/FW/boot.git", "secrets": {"token": "t1"}}).json()
    url = f"/api/projects/{r['id']}"
    assert (r["provider"], r["repo"], r["settings"]["api_url"], r["clone_url"]) == ("bitbucket_dc", "FW/boot", "https://bb.example", "https://bb.example/scm/fw/boot.git")
    c.patch(url, json={"clone_url": "https://bb.example/scm/FW/other.git"})
    assert held(r["id"])["token"] == "t1"
    c.patch(url, json={"clone_url": "https://bb.elsewhere.example/scm/FW/other.git"})
    assert "token" not in held(r["id"])  # a token never follows the project to another server
    c.patch(url, json={"clone_url": "https://bitbucket.org/team/fw.git", "secrets": {"token": "kim@example.com:t2"}})
    assert held(r["id"])["email"] == "kim@example.com" and held(r["id"])["token"] == "t2"
    v = c.patch(url, json={"clone_url": "https://bitbucket.org/team/fw.git", "secrets": {"token": "t3"}}).json()
    assert "email" not in held(r["id"]) and v["settings"]["api_url"] == ""
    assert c.patch(url, json={"clone_url": "https://gitlab.com/a/b.git"}).status_code == 422
    assert c.post("/api/projects", json={"name": "V"}).status_code == 422


def test_a_new_token_replaces_a_github_app(c):  # noqa: F811
    p = project(c, "App")
    with session() as s:
        s.get(Project, p["id"]).secrets = seal({"app_id": "1", "app_private_key": "k", "webhook_secret": "w"})
    c.patch(f"/api/projects/{p['id']}", json={"clone_url": "https://github.com/a/b.git"})
    assert held(p["id"])["app_id"] == "1"
    c.patch(f"/api/projects/{p['id']}", json={"clone_url": "https://github.com/a/b.git", "secrets": {"token": "t"}})
    assert held(p["id"]) == {"token": "t", "webhook_secret": "w"}


# ---- Confluence and Jira ---------------------------------------------------------------------

@pytest.mark.parametrize("product,url,site", [
    ("jira", "https://jira.example/secure/Dashboard.jspa", "https://jira.example"), ("jira", "https://dev.example/jira/browse/FW-7?x=1", "https://dev.example/jira"),
    ("jira", "https://dev.example:8443/jira/", "https://dev.example:8443/jira"), ("jira", "https://x.atlassian.net/jira/software/projects/FW/boards/1", "https://x.atlassian.net"),
    ("confluence", "https://x.atlassian.net", "https://x.atlassian.net/wiki"), ("confluence", "https://x.atlassian.net/wiki/spaces/DES/overview", "https://x.atlassian.net/wiki"),
    ("confluence", "https://dev.example/confluence/display/DES/Home", "https://dev.example/confluence"), ("confluence", "http://10.0.0.5:8090", "http://10.0.0.5:8090"), ("jira", "", "")])
def test_the_site_is_found_in_any_page_address(product, url, site):
    assert site_of(url, product) == site


REFUSE = httpx.Response(401, json={"message": "Client must be authenticated to access this resource.", "status-code": 401}, headers={"X-Seraph-LoginReason": "AUTHENTICATED_FAILED"})


@pytest.fixture
def server(monkeypatch):
    """`answer(request)` plays the servers. Returns the requests they saw."""
    seen = []

    def start(answer, **secrets):
        def handle(q):
            seen.append(q)
            return answer(q) or REFUSE
        monkeypatch.setattr(net, "client", lambda **k: httpx.Client(transport=httpx.MockTransport(handle), **k))
        return lambda jira="", confluence="", **kw: Atlassian(Knowledge(jira_url=jira, confluence_url=confluence, **kw), secrets)
    start.seen = seen
    return start


ME = httpx.Response(200, json={"displayName": "Kim"})


@pytest.mark.parametrize("mail,want", [(None, "Bearer pat"), ("kim", "Bearer pat"), ("kim", basic("kim", "pat"))])
def test_own_server_takes_a_personal_token_or_a_password(server, mail, want):
    at = server(lambda q: ME if q.headers.get("authorization") == want else None, jira_token="pat", jira_email=mail)
    a = at(jira="https://jira.example/jira/secure/Dashboard.jspa")
    assert a.check_jira().startswith("Connected as Kim")
    assert str(server.seen[-1].url) == "https://jira.example/jira/rest/api/2/myself"
    n = len(server.seen)
    a.check_jira()
    assert len(server.seen) == n + 1  # what worked is used from then on


def test_a_refusal_says_what_to_do(server):
    with pytest.raises(SignInRefused, match=r"refused the token.*signed in there.*Personal Access Tokens.*AUTHENTICATED_FAILED"):
        server(lambda q: None, jira_token="pat")(jira="https://jira.example").check_jira()
    with pytest.raises(SignInRefused, match="No Jira token is saved"):
        server(lambda q: None)(jira="https://jira.example").check_jira()
    with pytest.raises(SignInRefused, match="needs the email"):
        server(lambda q: None, jira_token="t")(jira="https://x.atlassian.net").check_jira()
    with pytest.raises(SignInRefused, match="refused"):  # a ticket in a review must not fail in silence
        server(lambda q: None, jira_token="pat")(jira="https://jira.example").ticket("FW-7")
    with pytest.raises(RuntimeError, match=r"sso\.example/login.*single sign-on"):
        server(lambda q: httpx.Response(302, headers={"location": "https://sso.example/login?token=x"}), jira_token="pat")(jira="https://jira.example").check_jira()
    with pytest.raises(RuntimeError, match="web page instead of data"):
        server(lambda q: httpx.Response(200, text="<html>"), jira_token="pat")(jira="https://jira.example").check_jira()


def test_cloud_tokens_with_scopes_go_through_the_gateway(server):
    login = basic("kim@example.com", "scoped")

    def answer(q):
        if q.url.path == "/_edge/tenant_info":
            assert "authorization" not in q.headers
            return httpx.Response(200, json={"cloudId": "abc-1"})
        if q.url.host != "api.atlassian.com" or q.headers.get("authorization") != login:
            return None
        path = q.url.path.removeprefix("/ex/confluence/abc-1/wiki/api/v2")
        if path == "/spaces":
            return httpx.Response(200, json={"results": [{"id": "9", "key": "DES", "name": "Design"}]})
        if path.endswith("/attachments"):
            return httpx.Response(200, json={"results": []})
        page = lambda i: {"id": i, "title": f"P{i}", "body": {"storage": {"value": "<p>x</p>"}}, "_links": {"webui": f"/spaces/DES/pages/{i}"}}  # noqa: E731
        if path == "/spaces/9/pages":
            first = "cursor" not in q.url.params
            return httpx.Response(200, json={"results": [page("1" if first else "2")], "_links": {"next": "/wiki/api/v2/spaces/9/pages?depth=root&cursor=n"} if first else {}})
        if path == "/pages/1/direct-children":
            return httpx.Response(200, json={"results": [{"id": "5", "type": "folder", "title": "F"}, {"id": "6", "type": "whiteboard", "title": "W"}]})
        if path == "/folders/5/direct-children":
            return httpx.Response(200, json={"results": [{"id": "7", "type": "page", "title": "P7"}]})
        return httpx.Response(200, json=page(path.split("/")[2]) if path.count("/") == 2 else {"results": []})
    a = server(answer, confluence_email="kim@example.com", confluence_token="scoped")(confluence="https://x.atlassian.net/wiki/home")
    assert a.check_confluence() == "Connected. 1 space can be read."
    docs, notes, cut = read_picks(a, "confluence", [Pick(node="space:DES", mode="tree", trail=[], title="")], 100)
    assert {i: d.trail for i, d in docs.items()} == {"1": ["space:DES"], "7": ["space:DES", "1", "folder:5"], "2": ["space:DES"]} and not notes and not cut
    assert docs["1"].url == "https://x.atlassian.net/wiki/spaces/DES/pages/1" and docs["7"].text == "x"


def test_own_confluence_under_a_path_reads_every_page(server):
    def answer(q):
        if q.headers.get("authorization") != "Bearer pat":
            return None
        if q.url.path.endswith("/child/attachment"):
            assert "/2/" in q.url.path  # page 1 says that it has none
            return httpx.Response(200, json={"results": []})
        assert q.url.path == "/confluence/rest/api/space/D/content/page"
        first = "start" not in q.url.params
        return httpx.Response(200, json={"results": [{"id": "1" if first else "2", "title": "P", "children": {"page": {"size": 0}, "attachment": {"size": 0 if first else 1}}, "body": {"storage": {"value": "<p>x</p>"}}, "_links": {"webui": "/display/D/P"}}],
                                         "_links": {"context": "/confluence", **({"next": "/rest/api/space/D/content/page?start=1"} if first else {})}})
    docs = read_picks(server(answer, confluence_token="pat")(confluence="https://dev.example/confluence/"), "confluence", [Pick(node="space:D", mode="tree", trail=[], title="")], 100)[0]
    assert list(docs) == ["1", "2"] and docs["1"].url == "https://dev.example/confluence/display/D/P"
