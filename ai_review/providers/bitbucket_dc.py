from __future__ import annotations

from . import address
from .base import PR, Event, Inline, Message, Provider, diff_block
from .bitbucket_cloud import SIGN, is_ours


class BitbucketDC(Provider):
    """Bitbucket Data Center. `api_url` is the site address, `repo` is PROJ/slug, auth is an HTTP access token."""

    def __init__(self, repo: str, secrets: dict, api_url: str = ""):
        super().__init__(repo, secrets, api_url)
        self.key, self.slug = repo.split("/", 1)
        self.base = f"/rest/api/1.0/projects/{self.key}/repos/{self.slug}"

    def clone_url(self) -> str:
        return address.clone_url("bitbucket_dc", self.repo, self.api)

    def head_source(self, pr: PR) -> tuple[str, str]:
        return self.clone_url(), f"refs/pull-requests/{pr.number}/from"

    @staticmethod
    def parse(headers: dict, body: dict) -> Event | None:
        kind = headers.get("x-event-key", "")
        pr = body.get("pullRequest")
        if not pr:
            return None
        who = body["actor"].get("name", "")
        trusted = not pr["toRef"]["repository"].get("public", False)
        name = {"pr:opened": "opened", "pr:from_ref_updated": "updated", "pr:merged": "closed", "pr:declined": "closed", "pr:deleted": "closed"}.get(kind)
        if name:
            return Event(name, pr["id"], kind == "pr:merged", who, trusted)
        if kind != "pr:comment:added":
            return None
        c = body["comment"]
        return Event("comment", pr["id"], False, who, trusted, c["text"], str(c["id"]), str(body.get("commentParentId") or c["id"]), bool(c.get("anchor")))

    def _pr(self, number: int) -> str:
        return f"{self.base}/pull-requests/{number}"

    def get_pr(self, number: int) -> PR:
        d = self.call("GET", self._pr(number))
        a, b = d["fromRef"], d["toRef"]
        return PR(number, d["title"], d.get("description") or "", d["author"]["user"]["name"], d["links"]["self"][0]["href"], a["latestCommit"],
                  a["displayId"], b["displayId"], bool(d.get("draft")), a["repository"]["id"] != b["repository"]["id"],
                  {"OPEN": "open", "MERGED": "merged"}.get(d["state"], "closed"))

    def post_inline(self, pr: PR, items: list[Inline]) -> list[str]:
        out = []
        for i in items:
            body = i.body + (f"\n\n{diff_block(i)}" if i.suggestion is not None else "") + f"\n\n{SIGN}"
            anchor = {"path": i.path, "line": i.end_line, "lineType": "ADDED" if i.changed else "CONTEXT", "fileType": "TO", "diffType": "EFFECTIVE"}
            out.append(str(self.call("POST", self._pr(pr.number) + "/comments", json={"text": body, "anchor": anchor})["id"]))
        return out

    def comment(self, number: int, body: str, existing: str = "") -> str:
        text = f"{body}\n\n{SIGN}"
        if existing:
            old = self.call("GET", f"{self._pr(number)}/comments/{existing}", ok_missing=True)
            if old:
                self.call("PUT", f"{self._pr(number)}/comments/{existing}", json={"text": text, "version": old["version"]})
                return existing
        return str(self.call("POST", self._pr(number) + "/comments", json={"text": text})["id"])

    def reply(self, ev: Event, body: str) -> None:
        self.call("POST", self._pr(ev.number) + "/comments", json={"text": f"{body}\n\n{SIGN}", "parent": {"id": int(ev.comment_id)}})

    def thread(self, ev: Event) -> list[Message]:
        root = self.call("GET", f"{self._pr(ev.number)}/comments/{ev.root_id}", ok_missing=True)
        out: list[Message] = []

        def walk(c: dict) -> None:
            out.append(Message(c["author"].get("name", ""), c["text"], is_ours(c["text"])))
            for k in c.get("comments", []):
                walk(k)
        if root:
            walk(root)
        return out

    def fixed(self, number: int, comment_id: str, body: str) -> None:
        self.call("POST", self._pr(number) + "/comments", json={"text": f"{body}\n\n{SIGN}", "parent": {"id": int(comment_id)}})

    def likes(self, number: int, comment_ids: list[str], maintainers: set[str]) -> dict[str, list[str]]:
        public = self.call("GET", self._pr(number))["toRef"]["repository"].get("public", False)
        out = {}
        for cid in comment_ids:
            got = self.call("GET", f"/rest/comment-likes/1.0/projects/{self.key}/repos/{self.slug}/pull-requests/{number}/comments/{cid}/likes", ok_missing=True) or {}
            who = [u["name"] for u in got.get("values", []) if not public or u["name"].lower() in maintainers]
            if who:
                out[cid] = who
        return out

    def describe(self, number: int, title: str, body: str) -> None:
        d = self.call("GET", self._pr(number))  # an update without the reviewers removes them
        self.call("PUT", self._pr(number), json={"version": d["version"], "title": title, "description": body, "reviewers": [{"user": {"name": r["user"]["name"]}} for r in d.get("reviewers", [])]})

    def status(self, sha: str, state: str, text: str, url: str) -> None:
        self.call("POST", f"/rest/build-status/1.0/commits/{sha}", json={
            "key": "ai-review", "name": "ai-review", "state": {"pending": "INPROGRESS", "success": "SUCCESSFUL"}.get(state, "FAILED"),
            "description": text[:255], "url": url})
