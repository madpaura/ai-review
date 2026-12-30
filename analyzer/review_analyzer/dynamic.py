"""Checks that build and run the pull request's code. This only ever happens in the sandbox."""
from __future__ import annotations

import re
import shlex
import shutil
import xml.etree.ElementTree as ET
from pathlib import Path

from . import embedded
from .common import Ctx, Finding, loads, run
from .static import sarif, tidy_after_build

WARNING = re.compile(r"^([^\s:][^:\n]*):(\d+):\d+: (warning|error|fatal error): (.+?)(?: \[(-W[^\]]+)\])?$", re.M)


def step(ctx: Ctx, name: str, cmd: str, cwd: Path, timeout: int, env: dict | None = None):
    r = run(cmd, cwd, timeout, env, shell=True)
    ctx.tools.append({"name": name, "status": "ok" if r.code == 0 else "timeout" if r.timed_out else "failed",
                      "detail": "" if r.code == 0 else "\n".join(x.strip()[-750:] for x in (r.err, r.out) if x.strip())})  # ninja reports errors on stdout
    return r


def compiler_output(ctx: Ctx, text: str) -> None:
    seen = set()
    for m in WARNING.finditer(text):
        key = (m[1], m[2], m[4])
        if key in seen:
            continue
        seen.add(key)
        error = m[3] != "warning"
        ctx.add(Finding("compiler", m[5] or m[3], "build", "critical" if error else "medium", m[4], m[1], int(m[2]), always=error))


def valgrind(ctx: Ctx, commands: list[str], timeout: int) -> None:
    logs = ctx.root / ".review-valgrind"
    logs.mkdir(exist_ok=True)
    lost = errors = 0
    for n, cmd in enumerate(commands):
        out = logs / f"{n}.%p.xml"
        # `cmd` is a command line from the project settings, so it is split like a shell would.
        r = run(["valgrind", "--leak-check=full", "--show-leak-kinds=definite,indirect", "--errors-for-leak-kinds=definite",
                 "--track-origins=yes", "--trace-children=yes", "--xml=yes", f"--xml-file={out}", *shlex.split(cmd)], ctx.root, timeout)
        ctx.tools.append({"name": f"valgrind: {cmd}", "status": "timeout" if r.timed_out else "ok" if r.code == 0 else "failed", "detail": r.err[-800:] if r.code else ""})
    for f in logs.glob("*.xml"):
        try:
            root = ET.parse(f).getroot()
        except ET.ParseError:
            continue
        for e in root.iter("error"):
            kind = e.findtext("kind", "")
            what = e.findtext("what") or e.findtext("xwhat/text") or kind
            frames = [(fr.findtext("fn", "?"), "/".join(x for x in (fr.findtext("dir"), fr.findtext("file")) if x), int(fr.findtext("line") or 0))
                      for fr in e.findall("stack[1]/frame")]
            spot = next(((fn, p, ln) for fn, p, ln in frames if p.startswith(str(ctx.root))), None)
            leak = kind.startswith("Leak_")
            lost += int(e.findtext("xwhat/leakedbytes") or 0)
            errors += 0 if leak else 1
            ctx.add(Finding("valgrind", kind, "memory", "high", f"{what}. Call path: {' ← '.join(fr[0] for fr in frames[:6])}",
                            spot[1] if spot else "", spot[2] if spot else 0, always=True,
                            fix="Free the block on every return path, including errors." if leak else "Check bounds, lifetime and initialisation at this access."))
    ctx.metrics["leaks"] = {"bytes_lost": lost, "memory_errors": errors}


SAN = re.compile(r"(?:ERROR: (AddressSanitizer|LeakSanitizer): ([\w-]+)|(\S+):(\d+):\d+: runtime error: (.+))")


def sanitizer(ctx: Ctx, text: str) -> None:
    for m in SAN.finditer(text):
        if m[5]:
            ctx.add(Finding("ubsan", "undefined-behaviour", "memory", "high", m[5], m[3], int(m[4]), always=True))
            continue
        tail = text[m.end(): m.end() + 6000]
        spot = next(((s[1], int(s[2])) for s in re.finditer(r"#\d+ \S+ in .+? (/[^:\s]+):(\d+)", tail) if s[1].startswith(str(ctx.root))), ("", 0))
        ctx.add(Finding("asan", m[2], "memory", "critical" if m[1] == "AddressSanitizer" else "high",
                        f"{m[1]} reported {m[2]} while the tests ran.", *spot, always=True))


def coverage(ctx: Ctx, path: Path) -> None:
    hits: dict[str, dict[int, int]] = {}
    if path.suffix == ".info":
        cur = ""
        for ln in path.read_text("utf-8", "replace").splitlines():
            if ln.startswith("SF:"):
                cur = ctx.rel(ln[3:])
            elif ln.startswith("DA:"):
                n, h, *_ = ln[3:].split(",")
                hits.setdefault(cur, {})[int(n)] = int(h)
    else:
        for c in ET.parse(path).getroot().iter("class"):
            d = hits.setdefault(ctx.rel(c.get("filename", "")), {})
            for ln in c.iter("line"):
                d[int(ln.get("number", 0))] = int(ln.get("hits", 0))
    total = covered = 0
    for p, lines in hits.items():
        missed = []
        for n, h in sorted(lines.items()):
            if ctx.touches(p, n):
                total += 1
                covered += h > 0
                if not h:
                    missed.append(n)
        for a, b in spans(missed):
            if b - a >= 2:
                ctx.add(Finding("coverage", "untested-change", "test", "low", f"No test runs lines {a} to {b}.", p, a, b))
    ctx.metrics["diff_coverage"] = round(100 * covered / total, 1) if total else None


def spans(nums: list[int]) -> list[tuple[int, int]]:
    out: list[list[int]] = []
    for n in nums:
        if out and n <= out[-1][1] + 2:
            out[-1][1] = n
        else:
            out.append([n, n])
    return [(a, b) for a, b in out]


def execute(ctx: Ctx, base: Path | None) -> None:
    build, checks = ctx.config.get("build", {}), ctx.config.get("checks", {})
    emb = ctx.config.get("embedded", {})
    limit = int(build.get("timeout", 900))

    if build.get("command"):
        r = step(ctx, "build", build["command"], ctx.root, limit)
        compiler_output(ctx, r.out + "\n" + r.err)
        if r.code:
            ctx.add(Finding("build", "build-failed", "build", "critical", "The build fails on this branch.", always=True,
                            fix="The end of the build log is in the run details."))
    if checks.get("static", True) and build.get("command"):
        tidy_after_build(ctx)
    if build.get("test_command"):
        r = step(ctx, "tests", build["test_command"], ctx.root, limit)
        ctx.metrics["tests_passed"] = r.code == 0
        sanitizer(ctx, r.out + "\n" + r.err)
        if r.code:
            ctx.add(Finding("tests", "tests-failed", "test", "high", "The test command fails on this branch.", always=True,
                            fix="The end of the test log is in the run details."))
    if checks.get("coverage", True) and build.get("coverage_file") and (ctx.root / build["coverage_file"]).is_file():
        coverage(ctx, ctx.root / build["coverage_file"])
    if checks.get("leaks", True) and build.get("leak_commands"):
        valgrind(ctx, build["leak_commands"], limit)

    if emb.get("enabled"):
        cmd = emb.get("build_command") or build.get("command")
        if not cmd:
            ctx.tools.append({"name": "tcm-fitment", "status": "skipped", "detail": "no firmware build command"})
        else:
            env = embedded.build_flags_shim(ctx.root)
            r = step(ctx, "firmware build", cmd, ctx.root, limit, env)
            log = r.out + "\n" + r.err
            compiler_output(ctx, log)
            if base:
                step(ctx, "firmware build (base)", cmd, base, limit, embedded.build_flags_shim(base))
            if checks.get("static", True) and not any(t["name"] == "clang-tidy (build)" for t in ctx.tools):
                tidy_after_build(ctx)
            note = embedded.analyse(ctx, base, log, r.code == 0)
            ctx.tools.append({"name": "tcm-fitment", "status": "failed" if note else "ok", "detail": note or ""})
            if r.code and not any(f.rule == "region-overflow" for f in ctx.findings):
                ctx.add(Finding("build", "firmware-build-failed", "build", "critical", "The firmware build fails on this branch.", always=True))

    for c in ctx.config.get("custom", []):  # any tool that can write SARIF
        out = ctx.root / c["sarif"]
        step(ctx, c["name"], c["command"], ctx.root, limit)
        if out.is_file():
            ctx.tools[-1]["status"] = "ok"  # many tools exit with an error when they find something
            sarif(ctx, loads(out.read_text("utf-8", "replace"), {}), c["name"], c.get("category", "static"))


def copy(src: Path, dst: Path) -> Path:
    shutil.copytree(src, dst, symlinks=True, ignore=shutil.ignore_patterns(".git"))
    return dst
