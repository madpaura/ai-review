import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault("AI_REVIEW_DATA_DIR", tempfile.mkdtemp(prefix="ai-review-test-"))
os.environ.setdefault("AI_REVIEW_SECRET_KEY", "test-key")
os.environ.setdefault("AI_REVIEW_ADMIN_PASSWORD", "test-password")
os.environ.setdefault("AI_REVIEW_SECURE_COOKIES", "0")
os.environ["ANTHROPIC_API_KEY"] = "test"

import pytest  # noqa: E402

from ai_review import db  # noqa: E402

db.init()


@pytest.fixture
def project():
    with db.session() as s:
        p = db.Project(slug=os.urandom(4).hex(), name="p", provider="github", repo="a/b", settings={}, secrets="")
        s.add(p); s.flush()
        return p.id
