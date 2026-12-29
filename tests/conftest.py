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

from ai_review import db  # noqa: E402

db.init()
