"""Try the dashboard without any account:  python tests/demo.py   (needs Docker and the analyzer image)

A stand-in GitHub serves the sample firmware and its pull request. The containers and tools are real. The AI
answers come from a script, so they show the layout and not the model's quality.
"""
import hashlib
import hmac
import json
import os
import sys
import tempfile
from pathlib import Path

sys.path[:0] = [str(Path(__file__).parent), str(Path(__file__).parent.parent)]
root = Path(tempfile.mkdtemp(prefix="ai-review-demo-"))
PORT = int(os.environ.get("PORT", "8080"))
os.environ |= {"AI_REVIEW_DATA_DIR": str(root / "data"), "AI_REVIEW_ADMIN_PASSWORD": "demo-password", "AI_REVIEW_SECURE_COOKIES": "0", "ANTHROPIC_API_KEY": "demo", "AI_REVIEW_PUBLIC_URL": f"http://localhost:{PORT}"}

from fakes import Fake, make_repo, publish, sh  # noqa: E402

repo = make_repo(root)
fake = Fake(root, repo)
os.environ |= {"ANTHROPIC_BASE_URL": fake.url, "AI_REVIEW_OSV_URL": fake.url}

from fastapi.testclient import TestClient  # noqa: E402

from ai_review import api, jobs, worker  # noqa: E402

HOOK = {"action": "opened", "pull_request": {"number": 1, "user": {"login": "sam"}, "author_association": "MEMBER"}}


def drain() -> None:
    while jobs.run_one(worker.HANDLERS):
        pass


with TestClient(api.app, headers={"X-AI-Review": "1"}) as c:
    c.post("/api/login", json={"name": "admin", "password": "demo-password"})
    team = c.post("/api/groups", json={"name": "Demo group"}).json()["id"]
    p = c.post("/api/projects", json={"name": "Motor firmware (demo)", "group_id": team, "provider": "github", "repo": "acme/firmware", "secrets": {"token": "t", "webhook_secret": "s"}, "settings": {
        "api_url": fake.url + "/api/v3", "knowledge": {"jira_url": fake.url},
        "build": {"test_command": "make test", "leak_commands": ["./build/test_parser"]},
        "embedded": {"enabled": True, "build_command": "make all", "elf": "build/firmware.elf", "max_growth_bytes": 256}}}).json()
    c.post(f"/api/projects/{p['id']}/documents", files={"file": ("parser-design.md", b"# Parser\nNames are at most 15 characters.")})
    c.post(f"/api/projects/{p['id']}/build-wiki")
    drain()
    for action in ("opened", "synchronize"):
        raw = json.dumps({**HOOK, "action": action}).encode()
        c.post(f"/hooks/{p['slug']}", content=raw, headers={"X-GitHub-Event": "pull_request", "X-Hub-Signature-256": "sha256=" + hmac.new(b"s", raw, hashlib.sha256).hexdigest()})
        drain()
        if action == "opened":
            sh("git", "checkout", "-q", "main", "--", "src/parser.c", cwd=repo["src"]); sh("git", "commit", "-qam", "fix parser", cwd=repo["src"])
            sh("git", "push", "-q", str(repo["bare"]), "HEAD:FW-7-filter", cwd=repo["src"])
            publish(repo["bare"], sh("git", "rev-parse", "HEAD", cwd=repo["src"]))

(root / "comments.json").write_text(json.dumps(fake.calls, indent=1))
print(f"\nDashboard: http://localhost:{PORT}  name: admin  password: demo-password\nComments the pull request received: {root / 'comments.json'}\n", flush=True)
import threading  # noqa: E402

import uvicorn  # noqa: E402

threading.Thread(target=worker.main, daemon=True).start()  # so buttons in the dashboard work too

uvicorn.run(api.app, host="127.0.0.1", port=PORT, log_level="warning")
