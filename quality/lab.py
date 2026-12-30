"""A whole ai-review installation in a temporary folder: the real worker, sandbox and database, and a simulated Git host."""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tests"))

from fakes import Fake, publish, sh  # noqa: E402, F401
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402

from ai_review import api, db, extras, jobs, worker  # noqa: E402

KEYS = ("tool", "rule", "category", "severity", "path", "line", "end_line", "message")


class Host(Fake):
    def route(self, method, path, d, headers):
        if path == "/v1/querybatch":  # what osv.dev says about this version
            return 200, {"results": [{"vulns": [{"id": "GHSA-462w-v97r-4m45"}]} if (q["package"]["name"], q["version"]) == ("jinja2", "2.10") else {} for q in d["queries"]]}
        return super().route(method, path, d, headers)


class Lab:
    def __init__(self, work: Path, bare: Path, image: str, settings: dict):
        self.host, self.bare = Host(work, {"src": bare, "bare": bare}), bare
        extras.settings = type("S", (), {"osv_url": self.host.url})
        db.init()
        self.client = TestClient(api.app, headers={"X-AI-Review": "1"})
        self.settings = {**settings, "api_url": self.host.url + "/api/v3", "sandbox": {"image": image, "memory_mb": 4096}}

    def __enter__(self) -> Lab:
        c = self.client.__enter__()
        c.post("/api/login", json={"name": "admin", "password": os.environ["AI_REVIEW_ADMIN_PASSWORD"]}).raise_for_status()
        if os.environ.get("QUALITY_LLM_URL"):  # an OpenAI-compatible server
            c.put("/api/llm", json={"settings": {"provider": "compatible", "base_url": os.environ["QUALITY_LLM_URL"], "model": os.environ["QUALITY_LLM_MODEL"]},
                                    "key": os.environ.get("QUALITY_LLM_KEY", "none")}).raise_for_status()
        p = c.post("/api/projects", json={"name": "Quality", "provider": "github", "repo": "acme/firmware", "settings": self.settings, "secrets": {"token": "t", "webhook_secret": "x"}})
        p.raise_for_status()
        self.project = p.json()["id"]
        return self

    def __exit__(self, *_) -> None:
        self.client.__exit__(None, None, None)
        self.host.server.shutdown()

    def review(self, head: str, title: str, branch: str = "change") -> dict:
        publish(self.bare, head)
        self.host.pr, self.host.branch = {"title": title, "body": ""}, branch
        self.host.calls.clear(); self.host.statuses.clear()
        self.client.post(f"/api/projects/{self.project}/review", json={"number": 1}).raise_for_status()
        while jobs.run_one(worker.HANDLERS):
            pass
        with db.session() as s:
            run = s.scalars(select(db.Run).order_by(db.Run.id.desc())).first()
            found = [{k: getattr(f, k) for k in KEYS} for f in s.scalars(select(db.FindingRow).where(db.FindingRow.run_id == run.id))]
            tools = run.tools + ([{"name": "review", "status": "failed", "detail": run.error}] if run.status != "done" else [])
            return {"found": found, "tools": tools, "comments": sum(k == "inline" for k, _ in self.host.calls), "statuses": list(self.host.statuses),
                    "notes": (run.summary or {}).get("notes", []), "ai": bool((run.metrics or {}).get("ai")), "seconds": (run.metrics or {}).get("seconds", 0)}
