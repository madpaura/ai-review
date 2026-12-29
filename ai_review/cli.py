from __future__ import annotations

import argparse
import logging
import threading

from . import db


def main() -> None:
    ap = argparse.ArgumentParser(prog="ai-review", description="Self-hosted code review for GitHub and Bitbucket.")
    ap.add_argument("role", choices=["server", "worker", "all"], help="'all' runs both in one process, for a trial")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8080)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    db.init()
    if a.role == "worker":
        from .worker import main as work
        work()
        return
    if a.role == "all":
        from .worker import main as work
        threading.Thread(target=work, daemon=True).start()
    import uvicorn
    uvicorn.run("ai_review.api:app", host=a.host, port=a.port)


if __name__ == "__main__":
    main()
