"""Git access. Each project has one bare mirror; each run gets plain exported trees with no .git."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from . import net
from .config import settings
from .providers import PR, Provider


class GitError(RuntimeError):
    pass


def git(args: list[str], cwd: Path | None = None, header: str = "", env: dict | None = None, timeout: int = 600) -> str:
    e = {"PATH": os.environ["PATH"], "HOME": str(settings.data_dir), "GIT_TERMINAL_PROMPT": "0", "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C.UTF-8"}
    e |= {k: v for k, v in os.environ.items() if k.lower() in ("https_proxy", "no_proxy", "ssl_cert_file", "git_ssl_cainfo")}
    if ca := net.bundle():
        e["GIT_SSL_CAINFO"] = str(ca)
    if header:  # through the environment, so the token is not in the process list or on disk
        e |= {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.extraHeader", "GIT_CONFIG_VALUE_0": header}
    p = subprocess.run(["git", "-c", "core.hooksPath=/dev/null", "-c", "core.quotePath=false", *args], cwd=cwd, env=e | (env or {}),
                       capture_output=True, timeout=timeout)
    if p.returncode:
        raise GitError(f"git {args[0]} failed: {p.stderr.decode('utf-8', 'replace')[-500:]}")
    return p.stdout.decode("utf-8", "replace")


class Blobs:
    """Many files of one repository through one git process. A process for each file takes longer than parsing it."""

    def __init__(self, repo: Path):
        self.p = subprocess.Popen(["git", "cat-file", "--batch"], cwd=repo, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                  env={"PATH": os.environ["PATH"], "HOME": str(settings.data_dir), "GIT_CONFIG_NOSYSTEM": "1", "LC_ALL": "C.UTF-8"})

    def __enter__(self) -> Blobs:
        return self

    def __exit__(self, *_) -> None:
        self.p.kill()
        self.p.communicate()

    def read(self, blob: str) -> str:
        try:
            self.p.stdin.write(f"{blob}\n".encode())
            self.p.stdin.flush()
        except OSError:
            raise GitError("git cat-file stopped") from None
        head = self.p.stdout.readline().split()  # <id> blob <size>, or <id> missing
        if len(head) != 3:
            raise GitError(f"git cat-file has no {blob}")
        size = int(head[2])
        data = self.p.stdout.read(size + 1)  # and a line feed
        if len(data) <= size:
            raise GitError("git cat-file stopped")
        return data[:-1].decode("utf-8", "replace")


def mirror(project_id: int) -> Path:
    d = settings.data_dir / "repos" / f"{project_id}.git"
    if not d.exists():
        d.parent.mkdir(parents=True, exist_ok=True)
        git(["init", "--bare", "-q", str(d)])
    return d


def mirrors() -> dict[int, Path]:
    return {int(d.stem): d for d in (settings.data_dir / "repos").glob("*.git") if d.stem.isdigit()}


def fetch(project_id: int, host: Provider, pr: PR | None = None, branch: str = "") -> tuple[Path, str, str]:
    """Fetch the base branch and the PR head. Returns (mirror, merge base, head)."""
    d = mirror(project_id)
    ref = branch or (pr.base_ref if pr else "")
    # A ref beginning with a dash would be read as an option; refs/heads/... never does.
    git(["fetch", "-q", "--no-tags", host.clone_url(), f"+refs/heads/{ref}:refs/ai-review/base/{ref}"], d, host.git_header())
    tip = git(["rev-parse", f"refs/ai-review/base/{ref}"], d).strip()
    if not pr:
        return d, tip, tip
    url, src = host.head_source(pr)
    # A fork may live elsewhere; do not send our credential to it unless it is the same host.
    same = url.split("/")[:3] == host.clone_url().split("/")[:3]
    git(["fetch", "-q", "--no-tags", url, f"+{src}:refs/ai-review/pr/{pr.number}"], d, host.git_header() if same else "")
    head = git(["rev-parse", f"refs/ai-review/pr/{pr.number}"], d).strip()
    return d, git(["merge-base", tip, head], d).strip(), head


def branches(host: Provider) -> tuple[list[str], str]:
    """All branch names, and the repository's default one."""
    out = git(["ls-remote", "--symref", host.clone_url(), "HEAD", "refs/heads/*"], header=host.git_header(), timeout=60)
    m = re.search(r"ref: refs/heads/(\S+)\s+HEAD", out)
    return sorted(set(re.findall(r"^[0-9a-f]+\s+refs/heads/(\S+)$", out, re.M)), key=str.lower), m[1] if m else ""


def default_branch(host: Provider) -> str:
    out = git(["ls-remote", "--symref", host.clone_url(), "HEAD"], header=host.git_header())
    m = re.search(r"ref: refs/heads/(\S+)\s+HEAD", out)
    return m[1] if m else "main"


def export(repo: Path, sha: str, dest: Path) -> None:
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as t:
        env = {"GIT_INDEX_FILE": f"{t}/index"}
        git(["read-tree", sha], repo, env=env)
        # Unlike `git archive`, this ignores export-ignore, which a PR could use to hide files.
        git(["--work-tree", str(dest), "checkout-index", "-a", "-q", f"--prefix={dest}/"], repo, env=env)


def read_file(root: Path, rel: str, limit: int = 2_000_000) -> str | None:
    """Read a file from an untrusted checkout. Symlinks could point anywhere on this machine, so refuse them."""
    p = root / rel
    try:
        if p.resolve(strict=True) != root.resolve() / os.path.normpath(rel) or not p.is_file() or p.stat().st_size > limit:
            return None
        return p.read_text("utf-8", "replace")
    except (OSError, RuntimeError):
        return None


@dataclass
class FileDiff:
    path: str
    old_path: str = ""
    status: str = "modified"  # added | deleted | renamed | modified | binary
    hunks: list[str] = field(default_factory=list)
    added: list[int] = field(default_factory=list)  # new-side numbers of added lines
    visible: set[int] = field(default_factory=set)  # new-side numbers present in the diff
    removed: int = 0
    text: str = ""  # diff body with new-side line numbers, for the model

    @property
    def ranges(self) -> list[list[int]]:
        out: list[list[int]] = []
        for n in self.added:
            if out and n == out[-1][1] + 1:
                out[-1][1] = n
            else:
                out.append([n, n])
        return out


def diff(repo: Path, base: str, head: str) -> list[FileDiff]:
    raw = git(["diff", "--no-ext-diff", "--no-textconv", "--no-color", "-M", "-U4", base, head], repo)
    return parse_diff(raw)


def parse_diff(raw: str) -> list[FileDiff]:
    files: list[FileDiff] = []
    cur: FileDiff | None = None
    new = left_old = left_new = 0
    buf: list[str] = []

    def close() -> None:
        if cur:
            cur.text = "\n".join(buf)

    for ln in raw.split("\n"):
        in_hunk = left_old > 0 or left_new > 0
        if not in_hunk and ln.startswith("diff --git "):
            close()
            buf = []
            m = re.match(r'diff --git "?a/(.*?)"? "?b/(.*?)"?$', ln)
            cur = FileDiff(m[2] if m else "")
            files.append(cur)
        elif cur is None:
            continue
        elif not in_hunk and (m := re.match(r"@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)", ln)):
            left_old, new, left_new = int(m[1] or 1), int(m[2]), int(m[3] or 1)
            buf.append(ln)
        elif not in_hunk:
            if ln.startswith("new file"):
                cur.status = "added"
            elif ln.startswith("deleted file"):
                cur.status = "deleted"
            elif ln.startswith("rename from "):
                cur.status, cur.old_path = "renamed", ln[12:]
            elif ln.startswith("rename to "):
                cur.path = ln[10:]
            elif ln.startswith("Binary files"):
                cur.status = "binary"
            elif ln.startswith("+++ ") and ln[4:].strip('"\t').startswith("b/"):
                cur.path = ln[4:].strip('"\t')[2:]
        elif ln.startswith("+"):
            cur.added.append(new); cur.visible.add(new)
            buf.append(f"{new:>6} +{ln[1:]}")
            new += 1; left_new -= 1
        elif ln.startswith("-"):
            cur.removed += 1; left_old -= 1
            buf.append(f"       -{ln[1:]}")
        elif ln.startswith("\\"):
            continue
        else:
            cur.visible.add(new)
            buf.append(f"{new:>6}  {ln[1:]}")
            new += 1; left_new -= 1; left_old -= 1
    close()
    return files


def remove(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)
