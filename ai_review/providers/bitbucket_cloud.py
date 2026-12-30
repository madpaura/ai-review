from __future__ import annotations

from .base import MARK, PR, Event, Inline, Message, Provider, basic, diff_block

# Bitbucket shows HTML comments as text, so our own comments carry a plain signature instead.
SIGN = "*ai-review*"


class BitbucketCloud(Provider):
    """Access tokens use Bearer. Atlassian API tokens (app passwords ended in June 2026) use email + token."""
    api = "https://api.bitbucket.org/2.0"

    def headers(self) -> dict:
        if self.secrets.get("email"):
            return {"Authorization": basic(self.secrets["email"], self.secrets.get("token", ""))}
        return super().headers()

    def clone_url(self) -> str:
        return f"https://bitbucket.org/{self.repo}.git"

    def git_header(self) -> str:
        user = "x-bitbucket-api-token-auth" if self.secrets.get("email") else "x-token-auth"
        return "Authorization: " + basic(user, self.secrets.get("token", ""))

    def head_source(self, pr: PR) -> tuple[str, str]:
        return pr.fork_url or self.clone_url(), f"refs/heads/{pr.head_ref}"

    @staticmethod
    def parse(headers: dict, body: dict) -> Event | None:
        kind = headers.get("x-event-key", "")
        pr = body.get("pullrequest")
        if not pr:
            return None
        who = body["actor"].get("nickname") or body["actor"].get("display_name", "")
        # The payload does not say who is a member. In a private repository every commenter is one.
        trusted = bool(body["repository"].get("is_private"))
        name = {"pullrequest:created": "opened", "pullrequest:updated": "updated",
                "pullrequest:fulfilled": "closed", "pullrequest:rejected": "closed"}.get(kind)
        if name:
            return Event(name, pr["id"], kind.endswith("fulfilled"), who, trusted)
        if kind != "pullrequest:comment_created":
            return None
        c = body["comment"]
        return Event("comment", pr["id"], False, who, trusted, c["content"]["raw"], str(c["id"]),
                     str((c.get("parent") or {}).get("id") or c["id"]), bool(c.get("inline")))

    def _pr(self, number: int) -> str:
        return f"/repositories/{self.repo}/pullrequests/{number}"

    def get_pr(self, number: int) -> PR:
        d = self.call("GET", self._pr(number))
        src = d["source"].get("repository") or {}
        fork = src.get("full_name", "").lower() != self.repo.lower()
        author = d["author"].get("nickname") or d["author"].get("display_name", "")
        return PR(number, d["title"], d.get("description") or "", author, d["links"]["html"]["href"], d["source"]["commit"]["hash"],
                  d["source"]["branch"]["name"], d["destination"]["branch"]["name"], bool(d.get("draft")), fork,
                  {"OPEN": "open", "MERGED": "merged"}.get(d["state"], "closed"),
                  f"https://bitbucket.org/{src['full_name']}.git" if fork and src else "")

    def post_inline(self, pr: PR, items: list[Inline]) -> list[str]:
        out = []
        for i in items:
            body = i.body + (f"\n\n{diff_block(i)}" if i.suggestion is not None else "") + f"\n\n{SIGN}"
            where = {"path": i.path, "to": i.end_line} | ({"start_to": i.line} if i.end_line > i.line else {})
            out.append(str(self.call("POST", self._pr(pr.number) + "/comments", json={"content": {"raw": body}, "inline": where})["id"]))
        return out

    def comment(self, number: int, body: str, existing: str = "") -> str:
        data = {"content": {"raw": f"{body}\n\n{SIGN}"}}
        if existing and self.call("PUT", f"{self._pr(number)}/comments/{existing}", ok_missing=True, json=data):
            return existing
        return str(self.call("POST", self._pr(number) + "/comments", json=data)["id"])

    def reply(self, ev: Event, body: str) -> None:
        self.call("POST", self._pr(ev.number) + "/comments", json={"content": {"raw": f"{body}\n\n{SIGN}"}, "parent": {"id": int(ev.comment_id)}})

    def thread(self, ev: Event) -> list[Message]:
        chain, cid = [], ev.comment_id  # walk up the parents
        for _ in range(20):
            c = self.call("GET", f"{self._pr(ev.number)}/comments/{cid}", ok_missing=True)
            if not c:
                break
            text = c["content"]["raw"]
            chain.append(Message(c["user"].get("nickname") or c["user"].get("display_name", ""), text, is_ours(text)))
            cid = (c.get("parent") or {}).get("id")
            if not cid:
                break
        return chain[::-1]

    def fixed(self, number: int, comment_id: str, body: str) -> None:
        self.call("POST", self._pr(number) + "/comments", json={"content": {"raw": f"{body}\n\n{SIGN}"}, "parent": {"id": int(comment_id)}})
        self.call("POST", f"{self._pr(number)}/comments/{comment_id}/resolve", ok_missing=True)

    def describe(self, number: int, title: str, body: str) -> None:
        d = self.call("GET", self._pr(number))  # an update without the reviewers removes them
        self.call("PUT", self._pr(number), json={"title": title, "description": body, "reviewers": [{"uuid": r["uuid"]} for r in d.get("reviewers", [])]})

    def status(self, sha: str, state: str, text: str, url: str) -> None:
        self.call("POST", f"/repositories/{self.repo}/commit/{sha}/statuses/build", json={
            "key": "ai-review", "name": "ai-review", "state": {"pending": "INPROGRESS", "success": "SUCCESSFUL"}.get(state, "FAILED"),
            "description": text[:200], "url": url})


def is_ours(text: str) -> bool:
    return MARK in text or text.rstrip().endswith(SIGN)
