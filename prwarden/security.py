"""Password hashing, encrypted project secrets, webhook signatures and text that goes into comments."""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
import secrets as pysecrets

from cryptography.fernet import Fernet

from .config import settings


def _fernet() -> Fernet:
    key = settings.secret_key
    if not key:  # trial installs: keep a generated key beside the data
        f = settings.data_dir / "secret.key"
        if not f.exists():
            fd = os.open(f, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w") as fh:
                fh.write(pysecrets.token_urlsafe(48))
        key = f.read_text()
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def seal(data: dict) -> str:
    return _fernet().encrypt(json.dumps(data).encode()).decode()


def unseal(text: str) -> dict:
    return json.loads(_fernet().decrypt(text.encode())) if text else {}


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    return salt.hex() + "$" + hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=2**26).hex()


def check_password(password: str, stored: str) -> bool:
    salt, want = stored.split("$")
    got = hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15, r=8, p=1, maxmem=2**26).hex()
    return hmac.compare_digest(got, want)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def verify_signature(secret: str, body: bytes, header: str | None) -> bool:
    """GitHub, Bitbucket Cloud and Bitbucket Data Center all send `sha256=<hex hmac>`."""
    if not secret or not header or not header.startswith("sha256="):
        return False
    want = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(want.encode(), header[7:].encode())


def clean_markdown(text: str) -> str:
    """Neutralise model or tool text before it goes on a PR: no pings, no hidden comments, no remote images."""
    text = re.sub(r"<!--.*?(-->|$)", "", text, flags=re.S)
    text = re.sub(r"!\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"<\s*/?\s*(img|script|iframe|picture|source|video|a)\b[^>]*>", "", text, flags=re.I)
    return re.sub(r"(?<![\w`/])@(?=[A-Za-z0-9])", "@\u200b", text)
