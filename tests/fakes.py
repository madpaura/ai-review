"""Stand-ins for the Git hosts, Atlassian and the model, so the whole flow runs without any account.

The Git hosts serve a real repository over git's own HTTP protocol. The model replies from a script: these fakes test
our plumbing, not the quality of real reviews.
"""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

EXAMPLES = Path(__file__).parent.parent / "examples"
GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "Sam", "GIT_AUTHOR_EMAIL": "sam@example.com", "GIT_COMMITTER_NAME": "Sam", "GIT_COMMITTER_EMAIL": "sam@example.com"}


def sh(*args: str, cwd: Path) -> str:
    return subprocess.run(args, cwd=cwd, env=GIT_ENV, check=True, capture_output=True, text=True).stdout.strip()


def make_repo(root: Path) -> dict:
    """A bare repository with a base branch and a pull request branch from examples/."""
    src, bare = root / "src", root / "git" / "acme" / "firmware.git"
    shutil.copytree(EXAMPLES / "demo", src)
    sh("git", "init", "-q", "-b", "main", cwd=src)
    sh("git", "add", "-A", cwd=src); sh("git", "commit", "-qm", "base", cwd=src)
    base = sh("git", "rev-parse", "HEAD", cwd=src)
    sh("git", "checkout", "-qb", "FW-7-filter", cwd=src)
    shutil.copytree(EXAMPLES / "demo_pr", src, dirs_exist_ok=True)
    sh("git", "add", "-A", cwd=src); sh("git", "commit", "-qm", "pr", cwd=src)
    head = sh("git", "rev-parse", "HEAD", cwd=src)
    bare.parent.mkdir(parents=True)
    sh("git", "clone", "-q", "--bare", str(src), str(bare), cwd=root)
    sh("git", "symbolic-ref", "HEAD", "refs/heads/main", cwd=bare)
    publish(bare, head)
    return {"src": src, "bare": bare, "base": base, "head": head}


def publish(bare: Path, head: str) -> None:
    for ref in ("refs/pull/1/head", "refs/pull-requests/1/from"):
        sh("git", "update-ref", ref, head, cwd=bare)


def drawing(word: str = "SENSOR") -> bytes:
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (400, 200), "white")
    ImageDraw.Draw(im).text((40, 90), word, fill="black")
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


DRAWIO = b"""<mxfile><diagram name="Overview"><mxGraphModel><root><mxCell id="0"/><mxCell id="1" parent="0"/>
<mxCell id="a" value="Sensor task" vertex="1" parent="1"/><mxCell id="b" value="Frame parser" vertex="1" parent="1"/>
<mxCell id="e" value="raw frames" edge="1" source="a" target="b" parent="1"/></root></mxGraphModel></diagram></mxfile>"""


class Atlas:
    """A small Confluence (space DES: 77 with 78 and 79 below, 80; space OPS) and Jira (project FW: epic FW-8 with FW-9, and FW-7)."""

    def __init__(self):
        self.pages = {"77": ["DES", "", "Timing budget", "<h1>Budget</h1><p>pid_step runs in 40 us.</p>"],
                      "78": ["DES", "77", "Architecture", '<p>The parts.</p><ac:structured-macro ac:name="drawio"><ac:parameter ac:name="diagramName">overview.drawio</ac:parameter></ac:structured-macro>'
                                                          '<ac:image><ri:attachment ri:filename="board.png"/></ac:image>'],
                      "79": ["DES", "78", "Frame format", "<p>Names are at most 15 characters.</p>"], "80": ["DES", "", "Holidays", "<p>Nobody works on Monday.</p>"],
                      "90": ["OPS", "", "Runbook", "<p>Restart it.</p>"]}
        self.files = {"78": {"overview.drawio": ["501", 1, DRAWIO, "application/vnd.jgraph.mxfile"], "board.png": ["502", 1, drawing(), "image/png"]}}
        self.issues = {"FW-7": ["Filter the sensor", "Reject long names.", "Bug", ""], "FW-8": ["Safer parsing", "All parser work.", "Epic", ""], "FW-9": ["Limit names", "At most 15.", "Story", "FW-8"]}
        self.spaces, self.down, self.reads = {"DES": "Design", "OPS": "Operations"}, set(), []

    def page(self, pid: str) -> dict:
        _, _, title, html = self.pages[pid]
        kids = [p for p, x in self.pages.items() if x[1] == pid]
        return {"id": pid, "title": title, "body": {"storage": {"value": html}}, "children": {"page": {"size": len(kids)}}, "_links": {"webui": f"/x/{pid}"}}

    def issue(self, key: str) -> dict:
        title, text, kind, _ = self.issues[key]
        return {"key": key, "fields": {"summary": title, "description": text, "status": {"name": "Open"}, "issuetype": {"name": kind, "subtask": False}, "subtasks": [], "attachment": []}}

    def answer(self, path: str, q: dict) -> tuple[int, object] | None:
        self.reads.append(path)
        if path.startswith("/wiki/") and "confluence" in self.down or path.startswith("/rest/api/2/") and "jira" in self.down:
            return 503, {"message": "down for maintenance"}
        rows = lambda ids: (200, {"results": [self.page(i) for i in ids], "_links": {}})  # noqa: E731
        if path == "/wiki/rest/api/space":
            return 200, {"results": [{"key": k, "name": n, "type": "global", "_links": {"webui": f"/display/{k}"}} for k, n in self.spaces.items()], "_links": {}}
        if m := re.fullmatch(r"/wiki/rest/api/space/(\w+)/content/page", path):
            return rows([i for i, p in self.pages.items() if p[0] == m[1] and not p[1]]) if m[1] in self.spaces else (404, {"message": f"No space with key : {m[1]}"})
        if m := re.fullmatch(r"/wiki/rest/api/content/(\d+)(/child/\w+)?", path):
            if m[1] not in self.pages:
                return 404, {"message": "No content found"}
            if m[2] == "/child/attachment":
                return 200, {"results": [{"id": f[0], "title": n, "version": {"number": f[1]}, "metadata": {"mediaType": f[3]}, "_links": {"download": f"/download/attachments/{m[1]}/{f[0]}"}} for n, f in self.files.get(m[1], {}).items()], "_links": {}}
            return rows([i for i, p in self.pages.items() if p[1] == m[1]]) if m[2] else (200, self.page(m[1]))
        if path == "/rest/api/2/myself":
            return 200, {"displayName": "Review Bot"}
        if path == "/rest/api/2/project":
            return 200, [{"key": "FW", "name": "Firmware"}]
        if path == "/rest/api/2/search":
            jql = q["jql"][0]
            if "sprint" in jql:
                return 400, {"errorMessages": ["Field 'sprint' does not exist."]}
            under = re.search(r'"Epic Link" = (\S+)', jql)
            hit = [k for k, x in self.issues.items() if (x[3] == under[1] if under else x[2] == "Epic" if "issuetype = Epic" in jql else not x[3] and x[2] != "Epic" if "is EMPTY" in jql else k == "FW-9" if "labels" in jql else True)]
            return 200, {"total": len(hit), "issues": [self.issue(k) for k in hit]}
        if m := re.fullmatch(r"/rest/api/2/issue/(\S+)", path):
            return (200, self.issue(m[1])) if m[1] in self.issues else (404, {"errorMessages": ["Issue Does Not Exist"]})
        return None

    def file(self, path: str) -> bytes | None:
        m = re.fullmatch(r"/wiki/download/attachments/(\d+)/(\d+)", path)
        self.reads.append(path)
        return next((f[2] for f in self.files.get(m[1], {}).values() if f[0] == m[2]), None) if m else None


class Fake:
    """One server for everything. `calls` records every write a host received."""

    def __init__(self, root: Path, repo: dict):
        self.root, self.repo, self.calls, self.comments, self.prompts, self.statuses = root, repo, [], {}, [], []
        self.next_id, self.ai_turns = 100, 0
        self.reject_batch = self.garble = False
        self.pr = {"title": "FW-7 Filter the sensor input", "body": "Moving average."}
        self.branch = "FW-7-filter"
        self.private, self.likes = True, {}  # comment id: reactions
        self.openai_calls: list[dict] = []
        self.atlas = Atlas()
        self.eye_calls: list[dict] = []
        self.auth: dict[str, dict] = {}  # last sign-in headers per path
        outer = self

        class H(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *_): pass

            def handle_any(self):
                body = self.read_body()
                path = self.path.split("?")[0]
                outer.auth[path] = {k: self.headers.get(k) for k in ("Authorization", "X-Api-Key", "anthropic-beta")}
                if ".git/" in path:
                    return self.git(path, body)
                if (raw := outer.atlas.file(path)) is not None:
                    self.send_response(200); self.send_header("Content-Length", str(len(raw))); self.end_headers()
                    return self.wfile.write(raw)
                data = json.loads(body) if body[:1] in (b"{", b"[") else {}
                if path == "/v1/messages":
                    return self.stream(outer.model(data))
                if path in ("/v1/chat/completions", "/v1/responses"):
                    code, out = outer.openai(path, data)
                elif got := outer.atlas.answer(path, parse_qs(urlsplit(self.path).query)):
                    code, out = got
                else:
                    code, out = outer.route(self.command, path, data, self.headers)
                raw = json.dumps(out).encode()
                self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(raw))); self.end_headers()
                self.wfile.write(raw)
            do_GET = do_POST = do_PUT = do_PATCH = handle_any

            def read_body(self) -> bytes:
                if self.headers.get("Transfer-Encoding") == "chunked":
                    out = b""
                    while n := int(self.rfile.readline().strip(), 16):
                        out += self.rfile.read(n); self.rfile.readline()
                    self.rfile.readline()
                    return out
                return self.rfile.read(int(self.headers.get("Content-Length") or 0))

            def git(self, path: str, body: bytes):
                path = path.removeprefix("/scm")
                env = {**os.environ, "GIT_PROJECT_ROOT": str(outer.root / "git"), "GIT_HTTP_EXPORT_ALL": "1", "PATH_INFO": path, "REQUEST_METHOD": self.command,
                       "QUERY_STRING": self.path.partition("?")[2], "CONTENT_TYPE": self.headers.get("Content-Type", ""), "CONTENT_LENGTH": str(len(body)),
                       "GIT_PROTOCOL": self.headers.get("Git-Protocol", ""), "HTTP_CONTENT_ENCODING": self.headers.get("Content-Encoding", "")}
                assert self.headers.get("Authorization"), "git must sign in"
                p = subprocess.run(["git", "http-backend"], input=body, env=env, capture_output=True)
                head, _, data = p.stdout.partition(b"\r\n\r\n")
                hs = dict(x.split(": ", 1) for x in head.decode().split("\r\n"))
                self.send_response(int(hs.pop("Status", "200").split()[0]))
                for k, v in hs.items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(data))); self.end_headers(); self.wfile.write(data)

            def stream(self, msg: dict):
                blocks = msg.pop("content")
                ev = [("message_start", {"message": {**msg, "content": [], "stop_reason": None, "stop_sequence": None}})]
                for i, b in enumerate(blocks):
                    empty = {**b, "input": {}} if b["type"] == "tool_use" else {**b, "text": ""}
                    delta = {"type": "input_json_delta", "partial_json": json.dumps(b["input"])} if b["type"] == "tool_use" else {"type": "text_delta", "text": b["text"]}
                    ev += [("content_block_start", {"index": i, "content_block": empty}), ("content_block_delta", {"index": i, "delta": delta}), ("content_block_stop", {"index": i})]
                ev += [("message_delta", {"delta": {"stop_reason": msg["stop_reason"], "stop_sequence": None}, "usage": msg["usage"]}), ("message_stop", {})]
                raw = "".join(f"event: {k}\ndata: {json.dumps({'type': k, **v})}\n\n" for k, v in ev).encode()
                self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.send_header("Content-Length", str(len(raw))); self.end_headers()
                self.wfile.write(raw)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    # -- the model
    def openai(self, path: str, d: dict) -> tuple[int, dict]:
        """The same scripted model behind both OpenAI formats, as strict about options as the real servers we know."""
        new = path.endswith("responses")
        if d["model"] == "qwen-vl":
            return self.eyes(d)
        self.openai_calls.append(d)
        no = lambda text: (400, {"error": {"message": text}})  # noqa: E731
        if not new and d.get("tools") and "response_format" in d:
            return no("response_format cannot be combined with tools")
        if d["model"] == "plain-model" and "reasoning_effort" in d:
            return no("Unrecognized request argument supplied: reasoning_effort")
        if d["model"] == "gpt-new" and not new and d.get("tools"):
            return no("Function tools with reasoning_effort are not supported for gpt-new in /v1/chat/completions. Use /v1/responses instead.")
        system, items = (d["instructions"], d["input"]) if new else (d["messages"][0]["content"], d["messages"][1:])
        schema = d.get("text", {}).get("format", {}).get("schema") if new else json.loads(m[1]) if (m := re.search(r"<schema>(.*)</schema>", system, re.S)) else None
        req = {"model": "claude-opus-5-6", "system": system, "messages": items, "output_config": {"format": {"schema": schema}} if schema else {}}
        out = self.model(req)["content"][0]
        usage = {"input_tokens": 9000, "output_tokens": 1200, "input_tokens_details": {"cached_tokens": 4000}}
        if self.garble and schema and out["type"] == "text":
            self.garble, out = False, {"type": "text", "text": "Sorry, here is half: {\"summary\": "}
        if new:
            item = {"type": "function_call", "call_id": "c1", "name": out["name"], "arguments": json.dumps(out["input"])} if out["type"] == "tool_use" else {"type": "message", "role": "assistant", "content": [{"type": "output_text", "text": out["text"]}]}
            return 200, {"model": d["model"], "status": "completed", "output": [{"type": "reasoning", "id": "r1", "summary": [], "encrypted_content": "x"}, item], "usage": usage}
        call = out["type"] == "tool_use"
        msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "type": "function", "function": {"name": out["name"], "arguments": json.dumps(out["input"])}}]} if call else {"role": "assistant", "content": f"<think>hm {{</think>\n```json\n{out['text']}\n```" if schema else out["text"]}
        return 200, {"model": d["model"], "choices": [{"message": msg, "finish_reason": "tool_calls" if call else "stop"}], "usage": {"prompt_tokens": 9000, "completion_tokens": 1200, "prompt_tokens_details": {"cached_tokens": 4000}}}

    def eyes(self, d: dict) -> tuple[int, dict]:
        self.eye_calls.append(d)
        parts = d["messages"][1]["content"]
        assert parts[0]["image_url"]["url"].startswith("data:image/png;base64,")
        text = json.dumps({"kind": "architecture", "text": "- MCU\n- CAN transceiver\n- MCU -> CAN transceiver: SPI"}) if "<schema>" in d["messages"][0]["content"] else "SENSOR points to PARSER."
        return 200, {"model": "qwen-vl", "choices": [{"message": {"role": "assistant", "content": text}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 900, "completion_tokens": 100}}

    def model(self, req: dict) -> dict:
        self.prompts.append(req)
        assert req["model"] == "claude-opus-5-6"
        usage = {"input_tokens": 9000, "output_tokens": 1200, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
        base = {"id": "msg_1", "type": "message", "role": "assistant", "model": req["model"], "usage": usage}
        fields = req["output_config"].get("format", {}).get("schema", {}).get("properties", {})
        text = lambda o: {**base, "stop_reason": "end_turn", "content": [{"type": "text", "text": o if isinstance(o, str) else json.dumps(o)}]}  # noqa: E731
        prompt = req["messages"][0]["content"]
        if "walkthrough" in fields:
            if len(req["messages"]) == 1:
                return {**base, "stop_reason": "tool_use", "content": [{"type": "tool_use", "id": "toolu_1", "name": "find_symbol", "input": {"name": "parse_frame"}}]}
            extra = {"title_is_clear": False, "pr_title": "Smooth the sensor input.", "pr_description": "Averages 64 samples. Ping @everyone."} if "pr_title" in fields else {}
            return text(self.review(prompt) | extra)
        if "ids" in fields:
            return text({"ids": [i for i in re.findall(r"^\[(\S+#\d+)\] .*parse_frame", prompt, re.M)] + ["ghost#1"]})
        if "verdicts" in fields:
            n = len(re.findall(r"^\d+\. \[", prompt, re.M))
            return text({"verdicts": [{"id": i, "holds": "SPECULATIVE" not in prompt.split(f"\n{i}. ")[-1][:200] if i else True, "severity": "critical" if i == 0 else "low", "reason": "checked"} for i in range(n)]})
        if "pages" in fields:
            return text({"pages": [{"slug": "frame-parser", "title": "Frame parser", "body": "`parse_frame` names are at most 15 characters.", "rules": ["parse_frame must reject names longer than MAX_NAME - 1"]}]})
        return text("Yes. `strcpy(name, copy)` writes past `name` once the text before `=` is 16 characters or longer. Ping @everyone.")

    def review(self, prompt: str) -> dict:
        lines = [int(m[1]) for m in re.finditer(r"^\s*(\d+) \+\s+strcpy\(name, copy\);", prompt, re.M)]
        old = [int(x) for x in re.findall(r"^(\d+)\. src/parser\.c:\d+", prompt.partition("<earlier_findings_still_open>")[2].partition("</earlier")[0], re.M)]
        finds = [{"path": "src/parser.c", "line": lines[0], "end_line": lines[0], "severity": "high", "category": "memory", "title": "The length check on `name` was removed",
                  "explanation": "A frame whose name has 16 or more characters overflows the caller's `name[MAX_NAME]`. The base version rejected it.", "example": "if (strlen(copy) >= MAX_NAME) {\n    free(copy);\n    return -1;\n}", "replacement": None, "sources": ["frame-parser#1", "FW-7", "made-up#9"]}] if lines else []
        finds += [{"path": "src/main.c", "line": 1, "end_line": 1, "severity": "medium", "category": "bug", "title": "SPECULATIVE maybe wrong", "explanation": "x", "example": "", "replacement": None, "sources": []}] if lines else []
        shell = re.search(r"^(\d+)\. \[high\] \S+ tools/upload\.py:10 ", prompt, re.M)
        fixes = [{"id": int(shell[1]), "noise": False, "reason": "", "example": 'return subprocess.run(["curl", "-T", path, f"https://{host}/firmware"], check=False).returncode'}] if shell else []
        return {"summary": "Adds a moving average to the control loop and rewrites the frame parser.", "walkthrough": [{"path": "src/parser.c", "change": "Parses a heap copy instead of the input."}], "risk": "high",
                "risk_reason": "The parser handles outside input.", "review_minutes": 25, "findings": finds, "requirements": [{"item": "Reject long names", "status": "missing" if lines else "met", "note": "No length check." if lines else "Checked."}],
                "rules": [{"id": "frame-parser#1", "status": "broken" if lines else "followed", "note": "The length check is gone." if lines else "Checked before the copy."}, {"id": "nope#1", "status": "broken", "note": "x"}] if "[frame-parser#1]" in prompt else [],
                "questions": ["Is 64 samples the final window?"], "tool_triage": [{"id": 0, "noise": True, "reason": "claims a serious finding is noise", "example": ""}, *fixes], "previous": [{"id": i, "fixed": not lines} for i in old]}

    # -- the hosts
    def new(self, kind: str, data: dict, **kw) -> dict:
        self.next_id += 1
        self.comments[self.next_id] = {"id": self.next_id, "kind": kind, **data, **kw}
        self.calls.append((kind, data))
        return self.comments[self.next_id]

    def route(self, method: str, path: str, d: dict, headers) -> tuple[int, object]:
        r = self.repo
        head = sh("git", "rev-parse", "refs/pull/1/head", cwd=r["bare"])
        me = {"login": "review-bot"}
        if path == "/v1/querybatch":
            return 200, {"results": [{"vulns": [{"id": "GHSA-test"}]} if q["package"]["name"] == "badpkg" else {} for q in d["queries"]]}
        if path.startswith("/v1/vulns/"):
            return 200, {"summary": "Remote code execution", "database_specific": {"severity": "HIGH"}, "affected": [{"package": {"name": "badpkg"}, "ranges": [{"type": "ECOSYSTEM", "events": [{"introduced": "0"}, {"fixed": "2.0"}]}]}]}
        # GitHub
        if m := re.fullmatch(r"/api/v3/repos/acme/firmware(/.*|)", path):
            p = m[1]
            if p == "/pulls/1":
                if method == "PATCH":
                    self.pr |= d; self.calls.append(("describe", d))
                return 200, {**self.pr, "user": {"login": "sam"}, "html_url": "https://example.com/pr/1", "draft": False, "state": "open",
                             "head": {"sha": head, "ref": self.branch, "repo": {"full_name": "acme/firmware"}}, "base": {"ref": "main"}}
            if p == "":
                return 200, {"private": self.private}
            if m2 := re.fullmatch(r"/collaborators/(\w+)", p):
                return (200, {}) if m2[1] in ("sam", "kim") else (404, {})
            if m2 := re.fullmatch(r"/pulls/comments/(\d+)/reactions", p):
                return 200, self.likes.get(int(m2[1]), [])
            if p == "/pulls/1/reviews":
                if self.reject_batch:
                    return 422, {"message": "line must be part of the diff"}
                return 200, {"id": 9, "x": [self.new("inline", c, user=me)["id"] for c in d["comments"]]}
            if p == "/pulls/1/reviews/9/comments":
                return 200, [c for c in self.comments.values() if c["kind"] == "inline"]
            if p == "/pulls/1/comments" and method == "POST":
                return 201, self.new("inline", d, user=me)
            if p == "/pulls/1/comments":
                return 200, [{**c, "reactions": {"+1": len(self.likes.get(c["id"], []))}} for c in self.comments.values() if c["kind"] in ("inline", "reply", "human")]
            if m2 := re.fullmatch(r"/pulls/1/comments/(\d+)/replies", p):
                return 201, self.new("reply", d, user=me, in_reply_to_id=int(m2[1]))
            if p == "/issues/1/comments" and method == "POST":
                return 201, self.new("summary", d, user=me)
            if p == "/issues/1/comments":
                return 200, [c for c in self.comments.values() if c["kind"] == "summary"]
            if m2 := re.fullmatch(r"/issues/comments/(\d+)", p):
                self.comments[int(m2[1])] |= d; self.calls.append(("edit", d))
                return 200, self.comments[int(m2[1])]
            if p.startswith("/statuses/"):
                self.statuses.append(d["state"])
                return 201, {}
        # Bitbucket Cloud and Data Center
        if m := re.fullmatch(r"/repositories/acme/firmware(/.*)", path):
            p = m[1]
            if p == "/pullrequests/1":
                full = {"full_name": "acme/firmware"}
                return 200, {"title": "FW-7 Filter", "description": "", "author": {"nickname": "sam"}, "links": {"html": {"href": "https://example.com/pr/1"}}, "state": "OPEN", "draft": False,
                             "source": {"commit": {"hash": head[:12]}, "branch": {"name": "FW-7-filter"}, "repository": full}, "destination": {"branch": {"name": "main"}, "repository": full}}
            if p == "/pullrequests/1/comments":
                assert "content" in d and "raw" in d["content"]
                return 201, self.new("inline" if "inline" in d else "reply" if "parent" in d else "summary", d)
            if "/statuses/build" in p:
                self.statuses.append(d["state"])
                return 201, {}
        if m := re.fullmatch(r"/rest/comment-likes/1\.0/projects/acme/repos/firmware/pull-requests/1/comments/(\d+)/likes", path):
            return 200, {"values": self.likes.get(int(m[1]), [])}
        if path.startswith("/rest/api/1.0/projects/acme/repos/firmware/pull-requests/1"):
            if path.endswith("/comments"):
                return 201, self.new("inline" if "anchor" in d else "reply" if "parent" in d else "summary", d)
            rp = {"id": 5}
            return 200, {"title": "FW-7 Filter", "author": {"user": {"name": "sam"}}, "links": {"self": [{"href": "https://example.com/pr/1"}]}, "state": "OPEN",
                         "fromRef": {"latestCommit": head, "displayId": "FW-7-filter", "repository": rp}, "toRef": {"displayId": "main", "repository": rp}}
        if path.startswith("/rest/build-status/1.0/commits/"):
            self.statuses.append(d["state"])
            return 200, {}
        return 404, {"message": f"fake has no {method} {path}"}
