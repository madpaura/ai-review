"""Checks on the pull request as a whole: vulnerable dependencies, hygiene, and who should review."""
from __future__ import annotations

import json
import logging
import re
from collections import Counter
from fnmatch import fnmatch
from pathlib import Path, PurePosixPath

import httpx

from . import net
from .config import settings
from .gitops import FileDiff, git, read_file
from .knowledge.parse import language
from .providers import PR
from .schema import ProjectSettings

log = logging.getLogger(__name__)
TEST = re.compile(r"(^|/)(tests?|specs?|__tests__)/|(^|/)test_|[_.-](test|spec)\.", re.I)


def finding(tool: str, rule: str, category: str, severity: str, message: str, path: str = "", line: int = 0, fix: str = "") -> dict:
    return {"tool": tool, "rule": rule, "category": category, "severity": severity, "message": message, "path": path, "line": line,
            "end_line": line, "fix": fix, "suggestion": None, "always": True, "data": {}}


# ---- dependencies ----------------------------------------------------------------------------

def packages(path: str, text: str) -> dict[tuple[str, str, str], int]:
    """(ecosystem, name, version) -> line for the lock files we can read."""
    name, out = PurePosixPath(path).name, {}

    def add(eco: str, pkg: str, ver: str, pos: int) -> None:
        out.setdefault((eco, pkg, ver), text.count("\n", 0, pos) + 1)

    if re.fullmatch(r"requirements.*\.txt", name):
        for m in re.finditer(r"^([A-Za-z0-9._-]+)(?:\[[^\]]*\])?==([^\s;#\\]+)", text, re.M):
            add("PyPI", m[1].lower(), m[2], m.start())
    elif name in ("poetry.lock", "uv.lock", "Cargo.lock"):
        for m in re.finditer(r'^name = "([^"]+)"\nversion = "([^"]+)"', text, re.M):
            add("crates.io" if name == "Cargo.lock" else "PyPI", m[1], m[2], m.start())
    elif name == "package-lock.json":
        try:
            pk = json.loads(text).get("packages", {})
        except (ValueError, AttributeError):
            pk = {}
        for k, v in pk.items():
            if "node_modules/" in k and v.get("version"):
                add("npm", v.get("name") or k.split("node_modules/")[-1], v["version"], max(text.find(f'"{k}"'), 0))
    elif name == "go.sum":
        for m in re.finditer(r"^(\S+) v([^\s/]+) h1:", text, re.M):
            add("Go", m[1], m[2], m.start())
    return out


def dependencies(diffs: list[FileDiff], base: Path, head: Path) -> tuple[list[dict], dict]:
    new: dict[tuple, tuple[str, int]] = {}
    for d in diffs:
        if d.status == "deleted":
            continue
        now = packages(d.path, read_file(head, d.path, 20_000_000) or "")
        old = packages(d.path, read_file(base, d.old_path or d.path, 20_000_000) or "")
        new |= {k: (d.path, ln) for k, ln in now.items() if k not in old}
    if not new:
        return [], {"name": "dependencies", "status": "skipped", "detail": "no new package versions"}
    keys, out = list(new)[:1000], []
    try:
        with net.client(timeout=20) as c:
            r = c.post(f"{settings.osv_url}/v1/querybatch", json={"queries": [{"package": {"ecosystem": e, "name": n}, "version": v} for e, n, v in keys]})
            r.raise_for_status()
            for (eco, name, ver), res in zip(keys, r.json()["results"], strict=True):
                ids = [v["id"] for v in res.get("vulns", [])]
                if not ids:
                    continue
                d = c.get(f"{settings.osv_url}/v1/vulns/{ids[0]}").json() if len(out) < 20 else {}
                sev = str(d.get("database_specific", {}).get("severity", "")).lower()
                fixed = sorted({e["fixed"] for a in d.get("affected", []) if a.get("package", {}).get("name", "").lower() == name.lower()
                                for rg in a.get("ranges", []) if rg.get("type") != "GIT" for e in rg.get("events", []) if "fixed" in e})
                path, line = new[(eco, name, ver)]
                out.append(finding("osv", ids[0], "security", {"critical": "critical", "high": "high", "low": "low"}.get(sev, "medium"),
                                   f"{name} {ver} has {len(ids)} known {'vulnerability' if len(ids) == 1 else 'vulnerabilities'}: {', '.join(ids[:5])}. {d.get('summary', '')}".strip(),
                                   path, line, f"Fixed in {', '.join(fixed[:4])}." if fixed else ""))
    except (httpx.HTTPError, ValueError, KeyError) as e:
        return [], {"name": "dependencies", "status": "failed", "detail": f"could not query {settings.osv_url}: {type(e).__name__}"}
    return out, {"name": "dependencies", "status": "ok", "detail": f"{len(new)} new package versions"}


# ---- hygiene ---------------------------------------------------------------------------------

def hygiene(pr: PR, diffs: list[FileDiff], tickets: list[str], cfg: ProjectSettings, head: Path) -> list[dict]:
    out = []
    size = sum(len(d.added) + d.removed for d in diffs)
    if cfg.gate.max_lines and size > cfg.gate.max_lines:
        out.append(finding("pull-request", "too-large", "lint", "medium", f"This pull request changes {size:,} lines (limit {cfg.gate.max_lines:,}).",
                           fix="Split it into steps that can be reviewed and reverted on their own."))
    if cfg.gate.require_ticket and not tickets:
        out.append(finding("pull-request", "no-ticket", "lint", cfg.gate.fail_on, "No Jira key was found in the title, branch or description."))
    code = [d for d in diffs if language(d.path) and not TEST.search(d.path) and len(d.added) >= 10]
    if code and not any(TEST.search(d.path) and language(d.path) for d in diffs):
        out.append(finding("pull-request", "no-tests", "test", "low", f"{sum(len(d.added) for d in code)} lines of code were added and no test changed."))
    for d in diffs:
        if d.status == "binary" and (head / d.path).is_file() and not (head / d.path).is_symlink() and (head / d.path).stat().st_size > 5_000_000:
            out.append(finding("pull-request", "large-binary", "lint", "medium", "A binary over 5 MB is added to git history for good.", d.path, fix="Use Git LFS or an artifact store."))
        opened = False
        for ln in d.text.split("\n"):
            m = re.match(r"\s*(\d+) \+(<{7} |={7}$|>{7} )", ln)
            if m and m[2][0] != "=" and not (opened and m[2][0] == ">"):  # one comment for each conflict
                out.append(finding("pull-request", "conflict-marker", "build", "critical", "A merge conflict marker was committed.", d.path, int(m[1])))
                opened = m[2][0] == "<"
    return out


# ---- reviewers -------------------------------------------------------------------------------

def owner_match(pattern: str, path: str) -> bool:
    p = pattern.lstrip("/")
    if p.endswith("/"):
        p += "*"
    if "/" not in pattern.rstrip("/"):
        return any(fnmatch(part, p.rstrip("*").rstrip("/") or "*") for part in path.split("/")) or fnmatch(path, p)
    return fnmatch(path, p) or fnmatch(path, p.rstrip("/") + "/*")


def reviewers(repo: Path, base_sha: str, base: Path, diffs: list[FileDiff], author: str) -> list[str]:
    """Code owners first, then the people who changed these files most in the past."""
    text = next((t for f in ("CODEOWNERS", ".github/CODEOWNERS", ".bitbucket/CODEOWNERS", "docs/CODEOWNERS") if (t := read_file(base, f))), "")
    rules = [ln.split("#")[0].split() for ln in text.splitlines()]
    owners: Counter = Counter()
    for d in diffs:
        hit = next((r[1:] for r in reversed([r for r in rules if r]) if owner_match(r[0], d.path)), [])
        owners.update(o.lstrip("@") for o in hit)
    paths = [d.old_path or d.path for d in diffs if d.status != "added"][:100]
    past = Counter(git(["log", "-n", "300", "--no-merges", "--format=%an", base_sha, "--", *paths], repo).splitlines()) if paths else Counter()
    names = [n for n, _ in owners.most_common(3)] + [n for n, _ in past.most_common(5)]
    return [n for n in dict.fromkeys(names) if n and n.lower() != author.lower()][:3]
