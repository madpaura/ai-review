from __future__ import annotations

import re
import time

import jwt

from .base import MARK, PR, Event, Inline, Message, Provider, ProviderError, basic


class GitHub(Provider):
    api = "https://api.github.com"
    supports_suggestions = True

    def __init__(self, repo: str, secrets: dict, api_url: str = ""):
        if secrets.get("app_id") and secrets.get("app_private_key"):
            secrets = {**secrets, "token": self._app_token(repo, secrets, (api_url or self.api).rstrip("/"))}
        super().__init__(repo, secrets, api_url)

    @staticmethod
    def _app_token(repo: str, secrets: dict, api: str) -> str:
        t = int(time.time())
        app = jwt.encode({"iat": t - 60, "exp": t + 540, "iss": secrets["app_id"]}, secrets["app_private_key"], algorithm="RS256")
        p = Provider(repo, {"token": app}, api)
        inst = p.call("GET", f"/repos/{repo}/installation")
        return p.call("POST", f"/app/installations/{inst['id']}/access_tokens", json={"repositories": [repo.split("/")[1]]})["token"]

    def headers(self) -> dict:
        return {**super().headers(), "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}

    def clone_url(self) -> str:
        web = "https://github.com" if self.api == GitHub.api else re.sub(r"/api/v3$", "", self.api)
        return f"{web}/{self.repo}.git"

    def git_header(self) -> str:
        return "Authorization: " + basic("x-access-token", self.secrets.get("token", ""))

    def head_source(self, pr: PR) -> tuple[str, str]:
        return self.clone_url(), f"refs/pull/{pr.number}/head"

    @staticmethod
    def parse(headers: dict, body: dict) -> Event | None:
        kind, action = headers.get("x-github-event"), body.get("action")
        member = lambda o: o.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR")  # noqa: E731
        if kind == "pull_request":
            pr = body["pull_request"]
            name = {"opened": "opened", "reopened": "opened", "ready_for_review": "opened", "synchronize": "updated", "closed": "closed"}.get(action)
            return Event(name, pr["number"], bool(pr.get("merged")), pr["user"]["login"], member(pr)) if name else None
        if action != "created" or kind not in ("issue_comment", "pull_request_review_comment"):
            return None
        c = body["comment"]
        inline = kind == "pull_request_review_comment"
        if not inline and "pull_request" not in body["issue"]:
            return None
        number = body["pull_request"]["number"] if inline else body["issue"]["number"]
        return Event("comment", number, False, c["user"]["login"], member(c), c["body"] or "", str(c["id"]),
                     str(c.get("in_reply_to_id") or c["id"]) if inline else "", inline)

    def get_pr(self, number: int) -> PR:
        d = self.call("GET", f"/repos/{self.repo}/pulls/{number}")
        head_repo = (d["head"].get("repo") or {}).get("full_name", "")
        return PR(number, d["title"], d.get("body") or "", d["user"]["login"], d["html_url"], d["head"]["sha"], d["head"]["ref"],
                  d["base"]["ref"], bool(d.get("draft")), head_repo.lower() != self.repo.lower(), "merged" if d.get("merged") else d["state"])

    def _inline(self, i: Inline) -> dict:
        body = i.body
        if i.suggestion is not None:
            fence = "````" if "```" in i.suggestion else "```"
            body += f"\n\n{fence}suggestion\n{i.suggestion}{chr(10) if i.suggestion else ''}{fence}"
        c = {"path": i.path, "line": i.end_line, "side": "RIGHT", "body": f"{body}\n{MARK}"}
        if i.end_line > i.line:
            c |= {"start_line": i.line, "start_side": "RIGHT"}
        return c

    def post_inline(self, pr: PR, items: list[Inline]) -> list[str]:
        """One review with all comments, so people get one notification."""
        if not items:
            return []
        path = f"/repos/{self.repo}/pulls/{pr.number}"
        try:
            r = self.call("POST", f"{path}/reviews", json={"commit_id": pr.head_sha, "event": "COMMENT", "comments": [self._inline(i) for i in items]})
            got = self.call("GET", f"{path}/reviews/{r['id']}/comments?per_page=100")
            ids = {(c["path"], c["body"].strip()): str(c["id"]) for c in got}
            return [ids.get((i.path, self._inline(i)["body"].strip()), "") for i in items]
        except ProviderError as e:
            if e.status != 422:
                raise
        out = []  # GitHub rejects the whole review when one position is bad, so place them one by one
        for i in items:
            try:
                out.append(str(self.call("POST", f"{path}/comments", json={**self._inline(i), "commit_id": pr.head_sha})["id"]))
            except ProviderError as e:
                if e.status != 422:
                    raise
                out.append("")
        return out

    def comment(self, number: int, body: str, existing: str = "") -> str:
        body = f"{body}\n{MARK}"
        if existing:
            r = self.call("PATCH", f"/repos/{self.repo}/issues/comments/{existing}", ok_missing=True, json={"body": body})
            if r:
                return existing
        return str(self.call("POST", f"/repos/{self.repo}/issues/{number}/comments", json={"body": body})["id"])

    def reply(self, ev: Event, body: str) -> None:
        if ev.inline:
            self.call("POST", f"/repos/{self.repo}/pulls/{ev.number}/comments/{ev.root_id}/replies", json={"body": f"{body}\n{MARK}"})
        else:
            self.comment(ev.number, body)

    def thread(self, ev: Event) -> list[Message]:
        if ev.inline:
            items = self._pages(f"/repos/{self.repo}/pulls/{ev.number}/comments")
            items = [c for c in items if str(c.get("in_reply_to_id") or c["id"]) == ev.root_id]
        else:
            items = self._pages(f"/repos/{self.repo}/issues/{ev.number}/comments")[-12:]
        return [Message(c["user"]["login"], c["body"] or "", MARK in (c["body"] or "")) for c in items]

    def _pages(self, path: str) -> list[dict]:
        out: list[dict] = []
        for page in range(1, 31):
            got = self.call("GET", f"{path}?per_page=100&page={page}")
            out += got
            if len(got) < 100:
                break
        return out

    def fixed(self, number: int, comment_id: str, body: str) -> None:
        self.call("POST", f"/repos/{self.repo}/pulls/{number}/comments/{comment_id}/replies", ok_missing=True, json={"body": f"{body}\n{MARK}"})

    def likes(self, number: int, comment_ids: list[str], maintainers: set[str]) -> dict[str, list[str]]:
        want, good, team = set(comment_ids), ("+1", "heart", "hooray", "rocket"), {}
        private = None

        def member(login: str) -> bool:
            """In a public repository anyone can react, so ask whether this person belongs to it."""
            if login.lower() not in team:
                try:
                    team[login.lower()] = private or login.lower() in maintainers or self.call("GET", f"/repos/{self.repo}/collaborators/{login}", ok_missing=True) is not None
                except ProviderError:  # the token may not ask
                    team[login.lower()] = False
            return team[login.lower()]

        out: dict[str, list[str]] = {}
        for c in self._pages(f"/repos/{self.repo}/pulls/{number}/comments"):
            totals = c.get("reactions")
            if str(c["id"]) not in want or (totals and not any(totals.get(k) for k in good)):
                continue
            got = self._pages(f"/repos/{self.repo}/pulls/comments/{c['id']}/reactions")
            if got and private is None:
                private = bool(self.call("GET", f"/repos/{self.repo}").get("private"))
            who = [r["user"]["login"] for r in got if r["content"] in good and r.get("user") and r["user"].get("type") != "Bot" and member(r["user"]["login"])]
            if who:
                out[str(c["id"])] = who
        return out

    def describe(self, number: int, title: str, body: str) -> None:
        self.call("PATCH", f"/repos/{self.repo}/pulls/{number}", json={"title": title, "body": body})

    def status(self, sha: str, state: str, text: str, url: str) -> None:
        self.call("POST", f"/repos/{self.repo}/statuses/{sha}", json={"state": state, "context": "ai-review", "description": text[:140], "target_url": url})
