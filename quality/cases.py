"""Turns the planted changes into file trees, and scores what a review found."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from pathlib import Path

MARK = re.compile(r"[ ]?@(-?\d+|ok)@$")
NEAR = 3  # lines a finding may be away from the defect


def edit(root: Path, steps: list) -> dict:
    """Apply one group's steps under `root`. Returns the marks: {id: (path, line)} and the lines that must stay clean."""
    texts: dict[str, list[str]] = {}
    for path, old, new in steps:
        text = "\n".join(texts[path]) if path in texts else ((root / path).read_text() if old else "")
        if old and old not in text:
            raise ValueError(f"{path} does not contain: {old[:80]!r}")
        texts[path] = (text.replace(old, new, 1) if old else new).split("\n")
    marks: dict = {"ok": []}
    for path, lines in texts.items():
        for n, ln in enumerate(lines):
            if m := MARK.search(ln):
                lines[n] = ln[: m.start()]
                if m[1] == "ok":
                    marks["ok"].append((path, n + 1))
                else:
                    marks[int(m[1])] = (path, n + 1)
        f = root / path
        f.parent.mkdir(parents=True, exist_ok=True)
        if f.exists():
            f.unlink()  # it may be a hard link into the base tree
        f.write_text("\n".join(lines))
    return marks


def copy(base: Path, to: Path) -> Path:
    shutil.rmtree(to, ignore_errors=True)
    to.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["cp", "-rl", str(base), str(to)], check=True)
    return to


def changed(base: Path, head: Path, paths: list[str]) -> dict[str, list[list[int]]]:
    out = {}
    for p in paths:
        r = subprocess.run(["git", "diff", "--no-index", "-U0", "--no-color", str(base / p) if (base / p).exists() else os.devnull, str(head / p)], capture_output=True, text=True, errors="replace")
        got = [[int(a), int(a) + int(n or 1) - 1] for a, n in re.findall(r"^@@ -\S+ \+(\d+)(?:,(\d+))? @@", r.stdout, re.M) if n != "0"]
        if r.stdout:
            out[p] = got
    return out


RANK = ("info", "low", "medium", "high", "critical")


def score(want: dict, marks: dict, found: list[dict]) -> dict:
    """Which defects were found, by which tool, and what was said about lines that are fine."""
    hits: dict[int, list[dict]] = {}
    used: set[int] = set()
    for n, (pattern, _) in want.items():
        for i, f in enumerate(found):
            text = f"{f['tool']}/{f['rule']} {f['message']}"
            there = n <= 0 or (f["path"] == marks[n][0] and f["line"] - NEAR <= marks[n][1] <= max(f["end_line"], f["line"]) + NEAR)
            if there and re.search(pattern, text, re.I):
                hits.setdefault(n, []).append(f)
                used.add(i)
    spots = [marks[n] for n in want if n > 0]
    wrong = [f for i, f in enumerate(found) if i not in used and (f["path"], f["line"]) in marks["ok"] and RANK.index(f["severity"]) >= 2]
    extra = [f for i, f in enumerate(found) if i not in used and f not in wrong and not any(f["path"] == p and abs(f["line"] - ln) <= NEAR for p, ln in spots)]
    return {"hits": hits, "missed": [n for n in want if n not in hits], "wrong": wrong, "extra": extra}
