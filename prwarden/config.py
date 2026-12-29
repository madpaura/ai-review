"""Process settings, read from the environment once."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _bool(name: str, default: bool) -> bool:
    return os.environ.get(name, str(default)).lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    database_url: str
    data_dir: Path
    secret_key: str
    public_url: str
    default_image: str
    default_model: str
    admin_password: str
    secure_cookies: bool
    worker_threads: int
    osv_url: str


def load() -> Settings:
    data = Path(os.environ.get("PRW_DATA_DIR", "./data")).resolve()
    return Settings(
        database_url=os.environ.get("PRW_DATABASE_URL", f"sqlite:///{data}/prwarden.db"),
        data_dir=data,
        secret_key=os.environ.get("PRW_SECRET_KEY", ""),
        public_url=os.environ.get("PRW_PUBLIC_URL", "http://localhost:8080").rstrip("/"),
        default_image=os.environ.get("PRW_ANALYZER_IMAGE", "prwarden/analyzer:latest"),
        default_model=os.environ.get("PRW_MODEL", "claude-opus-5-6"),
        admin_password=os.environ.get("PRW_ADMIN_PASSWORD", ""),
        secure_cookies=_bool("PRW_SECURE_COOKIES", True),
        worker_threads=int(os.environ.get("PRW_WORKER_THREADS", "2")),
        osv_url=os.environ.get("PRW_OSV_URL", "https://api.osv.dev").rstrip("/"),
    )


settings = load()
