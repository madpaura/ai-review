import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
os.environ.setdefault("PRW_DATA_DIR", tempfile.mkdtemp(prefix="prw-test-"))
os.environ.setdefault("PRW_SECRET_KEY", "test-key")
os.environ.setdefault("PRW_ADMIN_PASSWORD", "test-password")
os.environ.setdefault("PRW_SECURE_COOKIES", "0")
os.environ["ANTHROPIC_API_KEY"] = "test"

from prwarden import db  # noqa: E402

db.init()
