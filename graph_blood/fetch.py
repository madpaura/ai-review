"""Download tree-sitter and its grammars into vendor/, in the versions of sources.txt. Every file must match its SHA-256.

They are the C sources of the packages in pyproject.toml, so both builders read code the same way."""
import hashlib
import io
import sys
import tarfile
import urllib.request
from pathlib import Path

HERE = Path(__file__).parent


def get(url: str, want: str) -> bytes:
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    if (got := hashlib.sha256(data).hexdigest()) != want:
        sys.exit(f"{url}\nhas SHA-256 {got}, not {want}")
    return data


for line in (HERE / "sources.txt").read_text().splitlines():
    if not line or line.startswith("#"):
        continue
    digest, dest, url = line.split()
    to = HERE / "vendor" / dest
    if url.endswith(".tar.gz"):  # the library itself: only the folder tree_sitter/core/lib
        with tarfile.open(fileobj=io.BytesIO(get(url, digest))) as t:
            for m in t.getmembers():
                _, _, rest = m.name.partition("/tree_sitter/core/lib/")
                if m.isfile() and rest and ".." not in rest.split("/"):
                    (to / rest).parent.mkdir(parents=True, exist_ok=True)
                    (to / rest).write_bytes(t.extractfile(m).read())
    elif not to.exists() or hashlib.sha256(to.read_bytes()).hexdigest() != digest:
        to.parent.mkdir(parents=True, exist_ok=True)
        to.write_bytes(get(url, digest))
