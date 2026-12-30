"""Shared helpers: running tools, the finding shape, and changed-line filtering."""
from __future__ import annotations

import difflib
import json
import os
import subprocess
from dataclasses import asdict, dataclass, field
from pathlib import Path

SEVERITIES = ("info", "low", "medium", "high", "critical")


@dataclass
class Finding:
    tool: str
    rule: str
    category: str  # lint | style | static | security | memory | embedded | test | build
    severity: str
    message: str
    path: str = ""
    line: int = 0
    end_line: int = 0
    fix: str = ""  # prose advice
    suggestion: str | None = None  # exact replacement for line..end_line
    always: bool = False  # report even when not on a changed line
    data: dict = field(default_factory=dict)


@dataclass
class Ctx:
    root: Path
    config: dict
    changed: dict[str, list[list[int]]]
    findings: list[Finding] = field(default_factory=list)
    tools: list[dict] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)
    base: Path | None = None  # the code before the change
    unguarded: dict[str, list[tuple[int, int]]] = field(default_factory=dict)  # functions that lost a lock, barrier or cache call
    unchecked: dict[str, list[tuple[int, int]]] = field(default_factory=dict)  # functions that lost a check or a clean-up

    def files(self, *exts: str) -> list[str]:
        return [p for p in sorted(self.changed) if p.lower().endswith(exts) and self.real(p)]

    def real(self, path: str) -> bool:
        f = self.root / path
        return f.is_file() and not f.is_symlink()

    def touches(self, path: str, start: int, end: int | None = None) -> bool:
        end = end or start
        return any(a <= end and start <= b for a, b in self.changed.get(path, ()))

    def affects(self, path: str, line: int) -> bool:
        """On a changed line, or in a function where the change took protection away. Such a change may have no new line at all."""
        return self.touches(path, line) or any(a <= line <= b for a, b in self.unguarded.get(path, ()))

    def rel(self, path: str) -> str:
        p = Path(path)
        if p.is_absolute():
            try:
                return str(p.relative_to(self.root))
            except ValueError:
                return str(p)
        return os.path.normpath(str(p))

    def add(self, f: Finding) -> None:
        if f.path:
            f.path = self.rel(f.path)
        f.end_line = max(f.end_line, f.line)
        self.findings.append(f)


@dataclass
class Result:
    code: int
    out: str
    err: str
    timed_out: bool = False


def run(cmd, cwd: Path, timeout: int = 300, env: dict | None = None, shell: bool = False) -> Result:
    full = {**os.environ, **(env or {})}
    try:
        p = subprocess.Popen(cmd, cwd=cwd, env=full, shell=shell, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
                             executable="/bin/bash" if shell else None)
    except FileNotFoundError as e:
        return Result(127, "", str(e))
    try:
        out, err = p.communicate(timeout=timeout)
        return Result(p.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"))
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, 9)
        out, err = p.communicate()
        return Result(124, out.decode("utf-8", "replace"), err.decode("utf-8", "replace"), True)


def loads(text: str, default):
    try:
        return json.loads(text)
    except (ValueError, TypeError):
        return default


def format_findings(ctx: Ctx, path: str, formatted: str, tool: str, severity: str = "info") -> None:
    """Turn 'original vs formatted' into one suggestion per hunk that touches the change."""
    original = (ctx.root / path).read_text("utf-8", "replace")
    a, b = original.splitlines(), formatted.splitlines()
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        if tag == "insert":  # anchor on the previous line so it can be replaced
            if i1 == 0:
                continue
            i1, j1 = i1 - 1, j1 - 1
        if ctx.touches(path, i1 + 1, i2):
            ctx.add(Finding(tool, "format", "style", severity, "Formatting differs from the project style.",
                            path, i1 + 1, i2, suggestion="\n".join(b[j1:j2])))


def dump(ctx: Ctx) -> dict:
    return {"findings": [asdict(f) for f in ctx.findings], "tools": ctx.tools, "metrics": ctx.metrics}
